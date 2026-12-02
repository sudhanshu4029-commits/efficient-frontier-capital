"""Walk-forward backtests. A = benchmark; B = theory only; the other books
add their views (efc.views.to_bl). All rebalance monthly, after costs.

Decision at month-end t uses only data dated ≤ t; the weights earn month t+1's returns."""

from datetime import date, datetime, time

import numpy as np
import pandas as pd

from efc.config import get_settings
from efc.execution.costs import cost_inr
from efc.views.to_bl import BOOK_SOURCES, book_target


def _months(con, start: date, end: date) -> list[date]:
    return [r[0] for r in con.execute(
        "select month_end from benchmark where month_end between ? and ? order by 1",
        [start, end]).fetchall()]


def _run_a(con, start, end) -> pd.DataFrame:
    b = con.execute("select month_end, ret from benchmark where month_end > ? and month_end <= ?"
                    " order by 1", [start, end]).df()
    nav = np.cumprod(1 + b["ret"].to_numpy())
    return pd.DataFrame({"month_end": b["month_end"], "nav_gross": nav, "nav_net": nav,
                         "turnover": 0.0, "status": "benchmark"})


def _run_book(con, book, start, end, settings, views_used) -> pd.DataFrame:
    months = _months(con, start, end)
    nav_g, nav_n = 1.0, 1.0
    w_drift: pd.Series | None = None
    rows = []
    for t, t1 in zip(months[:-1], months[1:], strict=True):
        ts = datetime.combine(t, time(18))  # after the month's last close
        res, _, views = book_target(con, book, t, ts, w_drift, settings)
        if views_used is not None:
            views_used += [{"book": book, "id": v.id, "as_of": v.as_of, "decision_ts": ts}
                           for v in views]
        w = res.weights[res.weights > 0]
        prev = w_drift if w_drift is not None else pd.Series(dtype=float)
        delta = w.reindex(w.index.union(prev.index), fill_value=0.0) - prev.reindex(
            w.index.union(prev.index), fill_value=0.0)
        nav_inr = settings.nav_inr * nav_n
        cost = sum(cost_inr("buy" if d > 0 else "sell", nav_inr * abs(d), settings.costs)
                   for d in delta if abs(d) > 1e-12) / nav_inr
        r = con.execute("select symbol, ret from returns_monthly where month_end = ?",
                        [t1]).df().set_index("symbol")["ret"]
        missing = [x for x in w.index if x not in r.index]
        r = r.reindex(w.index).fillna(0.0)  # a held stock with no return earns 0 (counted)
        rp = float(w @ r)
        nav_g *= 1 + rp
        nav_n *= (1 - cost) * (1 + rp)
        w_drift = w * (1 + r) / (1 + rp)
        rows.append({"month_end": t1, "nav_gross": nav_g, "nav_net": nav_n,
                     "turnover": float(delta[delta > 0].sum()), "status": res.status,
                     "missing_returns": len(missing)})
    return pd.DataFrame(rows)


def run_strategy(con, name: str, start: date = date(2012, 1, 31),
                 end: date | None = None, freq: str = "M", settings=None,
                 views_used: list | None = None) -> pd.DataFrame:
    if freq != "M":
        raise ValueError("only monthly rebalancing is defined (docs/decisions.md)")
    if name != "A" and name not in BOOK_SOURCES:
        raise ValueError(f"unknown book {name}")
    s = settings or get_settings()
    end = end or con.execute("select max(month_end) from benchmark").fetchall()[0][0]
    out = (_run_a(con, start, end) if name == "A"
           else _run_book(con, name, start, end, s, views_used))
    out["month_end"] = pd.to_datetime(out["month_end"])
    return out.reset_index(drop=True)
