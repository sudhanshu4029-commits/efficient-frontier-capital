"""Does each layer add anything? The same backtest for the index, theory and momentum books, with
identical costs and limits, then the checks that keep the answer honest."""

import json
import shutil
import tempfile
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import kurtosis, skew

from efc import DISCLAIMER
from efc.backtest.deflated import deflated_sharpe
from efc.backtest.walkforward import run_strategy
from efc.config import ROOT
from efc.data.membership import membership_mode
from efc.db import connect, write_lock
from efc.performance.bootstrap import sharpe_ci
from efc.performance.measures import measures
from efc.quant.factor_model import COLS, four_factor

END = date(2026, 11, 30)
# The AI books have no backtest: they are judged on the live record (decisions.md, ai_history_test).
WINDOWS = {
    "2012-2026": (date(2012, 1, 31), END, ("A", "B", "C")),
    "2023-2026": (date(2022, 12, 31), END, ("A", "B", "C")),
}
VARIANTS = ROOT / "docs" / "variants.csv"
OUT = ROOT / "backtests"
PATHS = ROOT / "data" / "backtests" / "paths.csv"  # monthly NAVs, for the charts; not committed


class LeakageError(AssertionError):
    pass


def trial_count(path: Path = VARIANTS) -> int:
    v = pd.read_csv(path)
    return int(((v["status"] == "run") & (v["book"] != "A")).sum())


def run_ablation(con, windows=None) -> pd.DataFrame:
    """Long table: window, book, month_end, NAVs, turnover, rf. `attrs["views"]` lists every view a
    backtest decision used, for the leakage audit."""
    rf = con.execute("select month_end, rf_monthly rf from rf").df()
    rf["month_end"] = pd.to_datetime(rf["month_end"])
    frames, used = [], []
    for name, (start, end, books) in (windows or WINDOWS).items():
        for book in books:
            d = run_strategy(con, book, start, end, views_used=used)
            frames.append(d.assign(window=name, book=book))
    out = pd.concat(frames, ignore_index=True).merge(rf, on="month_end", how="left")
    if out["rf"].isna().any():
        raise ValueError("a backtest month has no risk-free rate")
    out.attrs["views"] = used
    return out


def _returns(d: pd.DataFrame) -> np.ndarray:
    nav = np.r_[1.0, d.sort_values("month_end")["nav_net"].to_numpy()]
    return nav[1:] / nav[:-1] - 1


def ablation_table(df: pd.DataFrame, out_dir: Path = OUT, n_trials: int | None = None) -> Path:
    n = trial_count() if n_trials is None else n_trials
    rows = []
    for (window, book), d in df.groupby(["window", "book"]):
        d = d.sort_values("month_end")
        r, rf = _returns(d), d["rf"].to_numpy()
        r_m = _returns(df[(df["window"] == window) & (df["book"] == "A")])
        # The first month's turnover is the cost of building the book, not of running it.
        m = measures(r, r_m, rf, d["turnover"].iloc[1:])
        lo, hi = sharpe_ci(r, rf)
        ex = r - rf
        dsr = deflated_sharpe(
            ex.mean() / ex.std(ddof=1), n, skew(ex), kurtosis(ex, fisher=False), len(ex)
        )
        row = {"window": window, "book": book, "growth_of_1": d["nav_net"].iloc[-1], **m}
        row |= {"sharpe_lo": lo, "sharpe_hi": hi, "deflated_sharpe": dsr, "n_trials": n}
        if book == "A":  # the index against itself: these are rounding noise
            row |= dict.fromkeys(("jensen_alpha", "t_alpha", "info_ratio"))
        rows.append(row)
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "ablation_table.csv"
    pd.DataFrame(rows).round(6).to_csv(p, index=False, lineterminator="\n")
    return p


def factor_check(df: pd.DataFrame, factors: pd.DataFrame, out_dir: Path = OUT) -> Path:
    """Four-factor regression of each active book, over the months the factor file covers."""
    f = factors.assign(month_end=pd.to_datetime(factors["month_end"]))
    rows = []
    for (window, book), d in df[df["book"] != "A"].groupby(["window", "book"]):
        d = d.sort_values("month_end")
        x = d.assign(ex=_returns(d) - d["rf"].to_numpy())[["month_end", "ex"]]
        x = x.merge(f[["month_end", *COLS]], on="month_end").dropna()
        r = four_factor(x["ex"], x)
        last = x["month_end"].max().date()
        rows.append({"window": window, "book": book, "to": last, **vars(r)})
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "factor_check.csv"
    pd.DataFrame(rows).round(6).to_csv(p, index=False, lineterminator="\n")
    return p


def _live_views(con) -> list[dict]:
    """Views of every live decision, with the decision's time (or, if it placed no order, the time
    the target was finished)."""
    rows = con.execute(
        "select c.book, c.payload, coalesce((select min(p.decision_ts) from pending_orders p where "
        "p.book = c.book and p.as_of = (c.payload->>'as_of')::DATE), c.done_at) "
        "from cycle_steps c where c.step = 'CONSTRUCT' order by c.cycle_date, c.book"
    ).fetchall()
    return [
        {
            "book": book,
            "id": v["id"],
            "as_of": datetime.fromisoformat(v["as_of"]),
            "decision_ts": ts,
        }
        for book, raw, ts in rows
        for v in json.loads(raw).get("views", [])
    ]


def leakage_audit(con, out_dir: Path = OUT, backtest_views: list[dict] | None = None) -> Path:
    """Write audit.md; raise LeakageError if any view was not older than the decision using it."""
    live, back = _live_views(con), backtest_views or []
    late = [u for u in live + back if u["as_of"] >= u["decision_ts"]]
    lines = [
        "# Leakage audit",
        "",
        DISCLAIMER,
        "",
        f"**Result: {'FAIL' if late else 'PASS'}**",
        "",
        f"- Views used by live decisions: {len(live)}. Views not older than the decision "
        f"that used them: {len(late)}.",
        f"- Backtest decisions used {len(back)} momentum views. These are computed at the "
        "decision, so their time stamp proves nothing. The test in the last line covers them.",
        f"- Index membership: `{membership_mode(con)}`.",
        f"- Variants run so far (docs/variants.csv): {trial_count()}.",
        "- Look-ahead in prices: `test_poison_future_no_lookahead` corrupts all future data and "
        "checks that the past results of books B and C do not change.",
        "",
    ]
    lines += [f"- LATE: book {u['book']}, view {u['id']}" for u in late]
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "audit.md"
    p.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8", newline="\n")
    if late:
        raise LeakageError(f"{len(late)} views were not older than their decision; see {p}")
    return p


def run_all(db: Path, out_dir: Path = OUT, windows=None, paths: Path = PATHS) -> list[Path]:
    """The whole comparison, on a copy of the database so the live one is never held or changed."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / "copy.duckdb"
        with write_lock(wait_s=150):
            shutil.copy(db, copy)
        con = connect(copy)
        try:
            df = run_ablation(con, windows)
            used = df.attrs.pop("views")
            paths.parent.mkdir(parents=True, exist_ok=True)
            keep = ["window", "book", "month_end", "nav_net"]
            df[keep].to_csv(paths, index=False, lineterminator="\n")
            factors = con.execute("select * from factors").df()
            return [
                ablation_table(df, out_dir),
                factor_check(df, factors, out_dir),
                leakage_audit(con, out_dir, used),
            ]
        finally:
            con.close()
