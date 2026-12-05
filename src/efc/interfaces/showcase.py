"""Showcase mode: the fund as it can be shown to others. Stocks become codes such as FMCG-3, and
nothing is younger than three months.

Pages read a masked copy of the database. It is built by listing what may be shown, so a new table
or column stays out until it is added here."""

import json
import os
import random
import re
import threading
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

from efc.config import ROOT
from efc.db import connect
from efc.live.calendar import now_ist

BANNER = (
    "Showcase version: stocks appear as codes and prices as indices, and positions, views and "
    "prices are at least three months old."
)
HIDDEN = "Not shown in the showcase version."
DELAY_MONTHS = 3
SMALL = 4  # a sector with fewer index members would give a name away, so it joins OTHER
OUT = ROOT / "exports" / "linkedin"
_lock = threading.Lock()


def enabled() -> bool:
    return os.environ.get("EFC_SHOWCASE", "") not in ("", "0")


def today() -> date:
    return now_ist().date()


def cutoff(on: date | None = None, delay_months: int = DELAY_MONTHS) -> date:
    return (pd.Timestamp(on or today()) - pd.DateOffset(months=delay_months)).date()


def aliases(sectors: dict[str, str], path: Path) -> dict[str, str]:
    """Symbol → code. Kept in a private file so a code never changes; given out in random order so
    it can't be guessed from the alphabet."""
    known = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    new = sorted(set(sectors) - set(known))
    random.SystemRandom().shuffle(new)
    for s in new:
        used = [int(a.rsplit("-", 1)[1]) for a in known.values() if a.startswith(f"{sectors[s]}-")]
        known[s] = f"{sectors[s]}-{max(used, default=0) + 1}"
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(known, indent=0, sort_keys=True), encoding="utf-8")
    return {s: known[s] for s in sectors}


def showcase_frame(
    df: pd.DataFrame,
    ticker_cols: list[str],
    date_col: str,
    delay_months: int = DELAY_MONTHS,
    alias: dict[str, str] | None = None,
    on: date | None = None,
) -> pd.DataFrame:
    """Drop rows younger than the delay and replace tickers. An unknown ticker is hidden."""
    days = pd.to_datetime(df[date_col]).dt.date
    out = df[days <= cutoff(on, delay_months)].copy()
    for c in ticker_cols:
        out[c] = [(alias or {}).get(s, "hidden") for s in out[c]]
    return out


def mask_text(text: str, alias: dict[str, str]) -> str:
    names = "|".join(re.escape(s) for s in sorted(alias, key=len, reverse=True))
    return re.sub(rf"(?<![\w&-])({names})(?![\w&-])", lambda m: alias[m[1]], text)


# What may be shown, table by table. `al` holds (symbol, alias, sector); $cut is the last day shown.
COPY = {
    "universe": "select alias, alias, al.sector, al.sector, downloaded_at "
    "from src.universe join al using (symbol)",
    "past_universe": "select alias, al.sector, downloaded_at "
    "from src.past_universe join al using (symbol)",
    "membership": "select alias, from_date, case when to_date <= $cut then to_date end, '', as_of "
    "from src.membership join al using (symbol) where from_date <= $cut",
    # Prices are rebased to 100 at each stock's first close, so a level can't name it. Volumes and
    # share counts are scaled the other way, so traded values and market caps stay true.
    "prices_daily": "select date, alias, open / base, close / base, adj_close / base, "
    "volume * base, downloaded_at from src.prices_daily join al using (symbol) where date <= $cut",
    "returns_monthly": "select month_end, alias, ret, as_of "
    "from src.returns_monthly join al using (symbol) where month_end <= $cut",
    "shares_outstanding": "select alias, shares * base, as_of, downloaded_at "
    "from src.shares_outstanding join al using (symbol)",
    "data_flags": "select month_end, alias, kind, value, reviewed, as_of "
    "from src.data_flags join al using (symbol) where month_end <= $cut",
    "benchmark": "select * from src.benchmark where month_end <= $cut",
    "factors": "select * from src.factors where month_end <= $cut",
    "rf": "select * from src.rf where month_end <= $cut",
    "benchmark_daily": "select * from src.benchmark_daily where date <= $cut",
    "positions": "select book, date, alias, sign(qty), null, value_inr, as_of "
    "from src.positions join al using (symbol) where date <= $cut",
    "cash": "select * from src.cash where date <= $cut",
    "nav": "select * from src.nav where date <= $cut",
    "trades": "select book, '', fill_date, alias, side, null, null, value_inr, cost_inr, as_of "
    "from src.trades join al using (symbol) where fill_date <= $cut",
    "events": "select 'e' || row_number() over (order by as_of), alias, type, materiality, '', '', "
    "as_of, []::VARCHAR[], as_of from src.events join al using (symbol) where as_of::DATE <= $cut",
    "challenges": f"select view_id, '{HIDDEN}', strength, '[]', c.created_at from src.challenges c "
    "join src.views v on v.id = c.view_id where v.as_of::DATE <= $cut "
    "and c.created_at::DATE <= $cut",
}


def _sectors(con) -> dict[str, str]:
    got = con.execute("select symbol, sector from src.sectors").fetchall()
    n = dict(con.execute("select sector, count(*) from src.universe group by 1").fetchall())
    out = {s: sec if n.get(sec, 0) >= SMALL else "OTHER" for s, sec in got}
    for (s,) in con.execute("select distinct symbol from src.prices_daily").fetchall():
        out.setdefault(s, "OTHER")
    return out


def _view(v: dict, alias: dict[str, str]) -> dict:
    """A view with its size, odds and dates, but without the stock's name or any of the argument."""
    src = {"url": "", "title": HIDDEN, "quote": HIDDEN}
    return v | {
        "long": [alias.get(s, "hidden") for s in v["long"]],
        "short": [alias.get(s, "hidden") for s in v["short"]],
        "rationale": HIDDEN,
        "sources": [src | {"published_at": str(v["as_of"])}] if v["sources"] else [],
    }


def _copy_views(con, cut: date, alias: dict[str, str]) -> None:
    cur = con.execute("select * from src.views where as_of::DATE <= ?", [cut])
    cols = [c[0] for c in cur.description]
    for row in cur.fetchall():
        v = _view(dict(zip(cols, row, strict=True)), alias)
        v["sources"] = json.dumps(v["sources"])
        marks = ", ".join("?" * len(cols))
        con.execute(f"insert into views values ({marks})", [v[c] for c in cols])


def _copy_steps(con, cut: date, alias: dict[str, str]) -> None:
    """Of each decision: the outcome, vetoes, eased limits, target and views, all masked."""
    rows = con.execute(
        "select cycle_date, step, book, status, payload, done_at from src.cycle_steps "
        "where step in ('TRADE', 'CONSTRUCT') and cycle_date <= ?",
        [cut],
    ).fetchall()
    for day, step, book, status, raw, done in rows:
        p = json.loads(raw)
        if step == "TRADE":
            vetoes = [mask_text(x, alias) for x in p.get("vetoes", [])]
            keep = {"outcome": p["outcome"], "names": p.get("names", 0), "vetoes": vetoes}
        else:
            rule = [_view(v, alias) for v in p.get("views", [])]
            target = {alias.get(k, "hidden"): w for k, w in p.get("target", {}).items()}
            keep = {"as_of": p.get("as_of"), "target": target, "relaxations": p["relaxations"]}
            keep["views"] = rule
        con.execute(
            "insert into cycle_steps values (?, ?, ?, ?, ?, ?)",
            [day, step, book, status, json.dumps(keep), done],
        )


def build(src: Path, dst: Path, on: date, alias_file: Path) -> None:
    """Write the masked copy of `src` to `dst`."""
    cut = cutoff(on)
    con = connect(dst)
    try:
        con.execute(f"attach '{Path(src).as_posix()}' as src (read_only)")
        sec = _sectors(con)
        alias = aliases(sec, alias_file)
        first = dict(
            con.execute(
                "select symbol, first(close order by date) / 100 from src.prices_daily "
                "where close > 0 group by 1"
            ).fetchall()
        )
        rows = [(s, alias[s], sec[s], first.get(s, 1.0)) for s in sec]
        al = pd.DataFrame(rows, columns=["symbol", "alias", "sector", "base"])
        con.register("al", al)
        for table, sql in COPY.items():
            con.execute(f"insert into {table} {sql}", {"cut": cut} if "$cut" in sql else None)
        _copy_views(con, cut, alias)
        _copy_steps(con, cut, alias)
        con.unregister("al")
        con.execute("detach src")
    finally:
        con.close()


def masked(src: Path) -> Path:
    """The masked copy of `src` for today, built on first use. Kept beside it, never committed."""
    stamp = src.stat().st_mtime_ns
    dst = src.parent / f"showcase_{src.stem}_{stamp}_{cutoff():%Y%m%d}.duckdb"
    with _lock:
        if not dst.exists():
            part = dst.with_suffix(f".{os.getpid()}.part")
            part.unlink(missing_ok=True)
            build(src, part, today(), src.parent / "showcase_aliases.json")
            try:
                part.rename(dst)
            except FileExistsError:  # another process built it first
                part.unlink()
            for old in src.parent.glob("showcase_*.duckdb"):
                if old != dst:
                    try:
                        old.unlink()
                    except OSError:
                        pass  # still open in another tab: removed next time
    return dst


def _write_pngs(figs: list, paths: list[Path]) -> None:
    import plotly.io as pio

    pio.write_images(figs, paths, width=1200, height=675, scale=2)  # one browser for all of them


def export(out_dir: Path = OUT, paths: pd.DataFrame | None = None) -> list[Path]:
    """Charts for a post: masked, at least three months old, with the disclaimer on each image."""
    from efc.interfaces import charts, store

    src, _ = store.source(refresh=True)
    con = duckdb.connect(str(masked(src)), read_only=True)
    try:
        figs = charts.showcase_set(
            con, None if paths is None else showcase_frame(paths, [], "month_end")
        )
    finally:
        con.close()
    out_dir.mkdir(parents=True, exist_ok=True)
    out = [out_dir / f"{name}.png" for name in figs]
    _write_pngs([charts.for_image(fig, t, note, BANNER) for t, note, fig in figs.values()], out)
    return out


def saved_paths() -> pd.DataFrame | None:
    """Monthly NAVs of the last backtest, if it was run on this PC."""
    from efc.backtest.ablation import PATHS

    return pd.read_csv(PATHS, parse_dates=["month_end"]) if PATHS.exists() else None
