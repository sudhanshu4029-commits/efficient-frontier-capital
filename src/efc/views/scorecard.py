"""How good are the calls? Every finished view is scored once, by source (docs/decisions.md).

A view runs from the first close after it was entered to the last close of its horizon, or to the
day it was withdrawn. Hit = the realised return has the sign of q. An absolute view is measured
beyond its beta times the market's own return; a relative view is long minus short, equally
weighted."""

import json
from datetime import date, datetime, timedelta

import pandas as pd

from efc.live.calendar import MARKET_CLOSE
from efc.quant.scl import run_scl
from efc.views.schema import View
from efc.views.store import COLS, row_to_view

MAX_GAP_DAYS = 10  # between the last price all names share and the end of the horizon
BUCKETS = ((0.0, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.0))


def _views(con) -> list[tuple[View, datetime | None]]:
    """(view, withdrawn at). An AI view cut by the devil's advocate counts once, as the cut copy."""
    rows = [
        row_to_view(r)
        for r in con.execute(f"select {COLS} from views where status <> 'rejected'").fetchall()
    ]
    replaced = {v.supersedes: v.as_of for v in rows if v.supersedes}
    out = [(v, replaced.get(v.id)) for v in rows if replaced.get(v.id) != v.as_of]
    quant: dict[str, View] = {}
    for (raw,) in con.execute(
        "select payload from cycle_steps where step = 'CONSTRUCT' order by cycle_date, book"
    ).fetchall():
        for d in json.loads(raw).get("views", []):
            if d["source_type"] == "quant":
                quant.setdefault(d["id"], View(**d))
    return out + [(v, None) for v in quant.values()]


def _closes(con, names: list[str], a: date, b: date) -> pd.DataFrame:
    df = con.execute(
        "select date, symbol, adj_close from prices_daily where date between ? and ? and "
        "symbol in (select unnest(?::VARCHAR[]))",
        [a, b, names],
    ).df()
    return df.pivot(index="date", columns="symbol", values="adj_close")


def resolve_views(con, as_of: date) -> pd.DataFrame:
    """One row per finished view: realised return and whether it was a hit. A view that can't be
    scored because a name has no prices to the end (a merger, say) has no realised return."""
    betas: dict[date, pd.Series] = {}
    out = []
    for v, withdrawn in _views(con):
        end = (pd.Timestamp(v.as_of) + pd.DateOffset(months=v.horizon_months)).date()
        if withdrawn and withdrawn.date() < end:
            end = withdrawn.date()
        if end > as_of:
            continue
        first = v.as_of.date() + timedelta(days=v.as_of.time() >= MARKET_CLOSE)
        px = _closes(con, [*v.long, *v.short], first, end).dropna()
        who = {"id": v.id, "source_type": v.source_type, "analyst": v.analyst}
        who |= {"q": v.q, "p_hit": v.p_hit}
        gap = timedelta(days=MAX_GAP_DAYS)
        missing = len(px) == 0 or bool({*v.long, *v.short} - set(px.columns))
        if missing or px.index[-1].date() < end - gap or px.index[0].date() > first + gap:
            out.append(who | {"start": first, "end": end, "realised": None, "hit": None})
            continue
        if len(px) < 2:
            continue  # withdrawn before a full session: nothing to score
        r = px.iloc[-1] / px.iloc[0] - 1
        a, b = px.index[0].date(), px.index[-1].date()
        if v.kind == "relative":
            realised = r[v.long].mean() - r[v.short].mean()
        else:
            day = v.as_of.date()
            if day not in betas:
                betas[day] = run_scl(con, day)["beta"]
            lv = con.execute(
                "select first(level order by date), last(level order by date) from benchmark_daily "
                "where date between ? and ?",
                [a, b],
            ).fetchall()[0]
            rf_m = con.execute(
                "select rf_monthly from rf where month_end <= ? order by month_end desc limit 1",
                [day],
            ).fetchall()[0][0]
            rf = (
                (1 + rf_m) ** v.horizon_months - 1
                if not withdrawn
                else (1 + rf_m) ** ((b - a).days / 30.4) - 1
            )
            beta = betas[day].reindex(v.long).fillna(1.0)
            fair = rf + beta * (lv[1] / lv[0] - 1 - rf)
            realised = (r[v.long] - fair).mean()
        out.append(
            who
            | {
                "start": a,
                "end": b,
                "realised": float(realised),
                "hit": bool(realised * v.q > 0),
            }
        )
    return pd.DataFrame(out)


def score_views(con, as_of: date) -> pd.DataFrame:
    """Per source and analyst: count, hit rate, Brier score on p_hit, mean q and mean realised, and
    per p_hit bucket the count and the share that hit (the calibration curve). `unscored` counts
    finished views that could not be measured."""
    r = resolve_views(con, as_of)
    if r.empty:
        return pd.DataFrame()
    rows = {}
    for key, every in r.groupby(["source_type", "analyst"]):
        g = every[every["realised"].notna()].astype({"realised": float, "hit": float})
        row = {
            "n": len(g),
            "unscored": len(every) - len(g),
            "hit_rate": g["hit"].mean(),
            "brier": ((g["p_hit"] - g["hit"]) ** 2).mean(),
            "mean_q": g["q"].mean(),
            "mean_realised": g["realised"].mean(),
        }
        for lo, hi in BUCKETS:
            b = g[(g["p_hit"] >= lo) & ((g["p_hit"] < hi) | (hi == 1.0))]
            row[f"n {lo:.1f}-{hi:.1f}"] = len(b)
            row[f"hit {lo:.1f}-{hi:.1f}"] = b["hit"].mean() if len(b) else None
        rows[key] = row
    return pd.DataFrame.from_dict(rows, orient="index").rename_axis(["source_type", "analyst"])
