"""What the app shows, as plain tables. No Streamlit here, so it can be tested and reused."""

import json
from datetime import date

import numpy as np
import pandas as pd

from efc.config import get_settings
from efc.views.store import COLS, row_to_view

BOOK_NAMES = {
    "A": "Nifty 100 index",
    "B": "Theory only",
    "C": "Theory + momentum",
    "E": "Theory + momentum + AI",
    "H": "Theory + my views",
    "HE": "Everything",
}

NOTES = {
    "turnover_budget_used": "this month's 30% turnover is used up",
    "turnover_week_used": "the turnover open so far this month is used up",
}


def last_date(con) -> date | None:
    return con.execute("select max(date) from prices_daily").fetchall()[0][0]


def live_books(con) -> list[str]:
    have = {r[0] for r in con.execute("select distinct book from nav").fetchall()}
    return [b for b in BOOK_NAMES if b in have]


def nav_index(con) -> pd.DataFrame:
    """Every live book and the index, 100 at the close before the first fill, so the cost of buying
    the first portfolio counts."""
    n = con.execute("select date, book, nav_inr from nav order by date").df()
    if n.empty:
        return pd.DataFrame()
    n["date"] = pd.to_datetime(n["date"])
    w = n.pivot(index="date", columns="book", values="nav_inr") / get_settings().nav_inr * 100
    b = con.execute("select date, level from benchmark_daily order by date").df()
    level = b.assign(date=pd.to_datetime(b["date"])).set_index("date")["level"]
    before = level[level.index < w.index[0]]
    if before.empty:
        return pd.DataFrame()
    start = before.index[-1]
    w = pd.concat([pd.DataFrame(100.0, index=[start], columns=w.columns), w])
    w["A"] = level.reindex(w.index).ffill() / level[start] * 100
    return w[[c for c in BOOK_NAMES if c in w]].rename_axis("date")


def since_start(nav: pd.DataFrame) -> pd.DataFrame:
    """Return, gap to the index and worst fall of each column of `nav_index`."""
    r = nav.iloc[-1] / 100 - 1
    fall = (nav / nav.cummax() - 1).min()
    out = pd.DataFrame({"return": r, "against_index": r - r["A"], "worst_fall": fall})
    out.loc["A", "against_index"] = np.nan
    return out


def holdings(con, book: str) -> pd.DataFrame:
    return con.execute(
        "select p.symbol, s.sector, p.value_inr / n.nav_inr as weight, p.value_inr, p.date "
        "from positions p join nav n on n.book = p.book and n.date = p.date "
        "left join sectors s on s.symbol = p.symbol where p.book = ? and p.qty > 0 "
        "and p.date = (select max(date) from cash where book = ?) order by weight desc, p.symbol",
        [book, book],
    ).df()


def stored_views(con) -> pd.DataFrame:
    """Every human and AI view, newest first, with its sources and the case against it."""
    against = dict(
        con.execute("select view_id, strength || ': ' || counter_case from challenges").fetchall()
    )
    rows = con.execute(f"select {COLS} from views order by as_of desc, id").fetchall()
    out = []
    for v in map(row_to_view, rows):
        said = against.get(v.id) or against.get(v.supersedes or "")
        out.append(
            {
                "id": v.id,
                "as_of": v.as_of,
                "by": v.analyst,
                "source_type": v.source_type,
                "long": v.long,
                "short": v.short,
                "expected": v.q,
                "months": v.horizon_months,
                "confidence": v.confidence,
                "p_hit": v.p_hit,
                "status": v.status,
                "why": v.rationale,
                "sources": [s.model_dump(mode="json") for s in v.sources],
                "counter_case": said or "",
            }
        )
    return pd.DataFrame(out)


def committee(con) -> pd.DataFrame:
    """One row per book and decision day, newest first."""
    rows = con.execute(
        "select t.cycle_date, t.book, t.payload, c.payload from cycle_steps t "
        "left join cycle_steps c "
        "on c.cycle_date = t.cycle_date and c.book = t.book and c.step = 'CONSTRUCT' "
        "where t.step = 'TRADE' order by t.cycle_date desc, t.book"
    ).fetchall()
    out = []
    for day, book, raw, built in rows:
        p = json.loads(raw)
        eased = json.loads(built)["relaxations"] if built else []
        out.append(
            {
                "date": day,
                "book": book,
                "outcome": p["outcome"],
                "names": p.get("names", 0),
                "why": "; ".join(p.get("vetoes", []) or [NOTES.get(x, x) for x in eased]),
            }
        )
    return pd.DataFrame(out)


def coverage_table(con, coverage: dict[str, list[str]]) -> pd.DataFrame:
    """Covered companies with their latest reported year (₹ crore)."""
    f = con.execute(
        "select symbol, fy, item, value_inr_cr v from fin_annual where item in "
        "('revenue', 'ebitda', 'pat')"
    ).df()
    name = dict(con.execute("select symbol, company from universe").fetchall())
    out = []
    for sector, syms in coverage.items():
        for s in syms:
            row = {"symbol": s, "company": name.get(s, s), "sector": sector}
            mine = f[f["symbol"] == s]
            if len(mine):
                y = mine["fy"].max()
                last = mine[mine["fy"] == y].set_index("item")["v"]
                row |= {"year": f"FY{y}", "revenue": last.get("revenue"), "pat": last.get("pat")}
                row["ebitda_margin"] = last.get("ebitda", np.nan) / last.get("revenue", np.nan)
            out.append(row)
    cols = ["symbol", "company", "sector", "year", "revenue", "ebitda_margin", "pat"]
    return pd.DataFrame(out).reindex(columns=cols)
