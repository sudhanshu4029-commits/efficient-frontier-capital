"""The committee's monthly workbook: the textbook charts on the fund's own numbers, as native Excel
charts beside their data. Private: it names stocks."""

import json
from datetime import date, datetime, time
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference, ScatterChart, Series
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.styles import Font

from efc import DISCLAIMER
from efc.config import get_settings
from efc.interfaces import queries
from efc.portfolio.cal import cal_allocations
from efc.portfolio.frontier import frontier
from efc.portfolio.strategy_b import b_inputs
from efc.portfolio.tangency import stats, tangency
from efc.quant.scl import excess_panel, run_scl
from efc.views.momentum import momentum_views
from efc.views.schema import View
from efc.views.to_bl import book_mu, to_viewspec

BOLD = Font(bold=True)
BLUE, ORANGE, INK = "257DE0", "F47230", "191919"
RICHEST = ("HE", "E", "H", "C")  # the book with the most kinds of view first
TOP = 4  # first row of every table


def _sheet(wb: Workbook, title: str, lead: str):
    ws = wb.create_sheet(title)
    ws["A1"], ws["A2"] = DISCLAIMER, lead
    ws["A1"].font = BOLD
    ws.column_dimensions["A"].width = 24
    for c in "BCDEFGH":
        ws.column_dimensions[c].width = 16
    return ws


def _table(ws, df: pd.DataFrame, row: int = TOP, col: int = 1) -> int:
    """Write a table and return its last row."""
    for j, name in enumerate(df.columns, col):
        ws.cell(row, j, name).font = BOLD
    for i, vals in enumerate(df.itertuples(index=False), row + 1):
        for j, v in enumerate(vals, col):
            v = v.item() if isinstance(v, np.generic) else v
            ws.cell(i, j, round(v, 4) if isinstance(v, float) else v)
    return row + len(df)


def _dress(ch, x_title: str | None, y_title: str):
    """Size, titles that don't cover the numbers, and pale gridlines."""
    ch.style, ch.height, ch.width = 2, 11, 20
    ch.legend.position, ch.legend.overlay = "b", False
    for axis, title in ((ch.x_axis, x_title), (ch.y_axis, y_title)):
        axis.delete = False  # else Excel hides it
        axis.tickLblPos = "low"
        if title:
            axis.title = title
            axis.title.overlay = False
        if axis.majorGridlines is not None:
            line = LineProperties(solidFill="E6E6E6", w=9525)
            axis.majorGridlines.spPr = GraphicalProperties(ln=line)
    return ch


def _add(ch, ws, x: int, y: int, first: int, last: int, name: str, colour: str, line: bool) -> None:
    s = Series(
        Reference(ws, min_col=y, min_row=first, max_row=last),
        Reference(ws, min_col=x, min_row=first, max_row=last),
        title=name,
    )
    if line:
        s.marker.symbol = "none"
        s.graphicalProperties.line.solidFill = colour
        s.graphicalProperties.line.width = 22000
        s.smooth = False
    else:
        s.graphicalProperties.line.noFill = True
        s.marker.symbol, s.marker.size = "circle", 7
        s.marker.graphicalProperties.solidFill = colour
        s.marker.graphicalProperties.line.solidFill = "FFFFFF"
    ch.series.append(s)


def _views(con, day: date, universe) -> tuple[str, list[View]]:
    """(where from, views) of the last decision by the book with the most kinds of view. Before the
    first decision: the momentum view alone."""
    for book in RICHEST:
        r = con.execute(
            "select cycle_date, payload from cycle_steps where step = 'CONSTRUCT' and book = ? "
            "and cycle_date <= ? order by cycle_date desc limit 1",
            [book, day],
        ).fetchall()
        views = [View(**v) for v in json.loads(r[0][1]).get("views", [])] if r else []
        if views:
            return f"book {book}, decision of {r[0][0]}", views
    found = momentum_views(con, datetime.combine(day, time(15, 30)), universe)
    return "the momentum rule, as no book has decided yet", found


def _summary(wb, con, start: date, day: date) -> None:
    ws = wb.active
    ws.title = "Summary"
    ws["A1"], ws["A2"] = DISCLAIMER, f"Investment committee pack, {day:%B %Y}. Prices to {day}."
    ws["A1"].font = BOLD
    ws.column_dimensions["A"].width = 24
    d = queries.committee(con)
    row = TOP
    if len(d):
        days = pd.to_datetime(d["date"]).dt.date
        d = d[(days >= start) & (days <= day)].assign(date=lambda t: t["date"].astype(str))
    if len(d):
        d.columns = ["Decision", "Book", "Outcome", "Names", "Veto, hold or limit eased"]
        row = _table(ws, d) + 2
    else:
        ws.cell(row, 1, "No decision in this month.")
        row += 2
    nav = queries.nav_index(con)
    nav = nav[nav.index <= pd.Timestamp(day)] if len(nav) else nav
    if len(nav) > 1:
        s = queries.since_start(nav).mul(100).reset_index(names="Book")
        s.columns = ["Book", "Return since start %", "Gap to index %", "Worst fall %"]
        _table(ws, s.astype(object).where(s.notna(), None), row)


def excel_pack(con, month: str, out_dir: Path | None = None) -> Path:
    """Write reports/ic_pack_<yyyymm>.xlsx from what was known at the end of that month."""
    s = get_settings()
    start = datetime.strptime(month, "%Y%m").date()
    end = (pd.Timestamp(start) + pd.offsets.MonthEnd(0)).date()
    day = con.execute(
        "select max(date) from prices_daily where date between ? and ?", [start, end]
    ).fetchall()[0][0]
    if day is None:
        raise ValueError(f"no prices in {month}")
    x = b_inputs(con, day, s)
    if x is None:
        raise ValueError(f"not enough price history at {day}")
    names = list(x.cov.index)
    wide, mkt = excess_panel(con, day, s.window_months)
    sc = run_scl(con, day, s.window_months, s.min_obs_months)

    wb = Workbook()
    _summary(wb, con, start, day)

    f = frontier(x.mu, x.cov, x.sectors, s.limits)
    tan = tangency(x.mu, x.cov, 0.0, x.sectors, s.limits)
    index = stats(x.w_mkt, x.mu, x.cov, 0.0)
    risk, ret = "Risk, % a year", "Expected return above cash, % a year"
    note = "Expected returns are the ones that make the index optimal, not a forecast."
    ws = _sheet(wb, "Frontier", f"Efficient frontier within the fund's limits. {note}")
    last = _table(ws, pd.DataFrame({risk: f["sigma"] * 100, ret: f["target"] * 100}))
    pts = pd.DataFrame(
        {
            "Portfolio": ["Index weights", "Best Sharpe"],
            risk: [index.sigma * 100, tan.sigma * 100],
            ret: [index.exp_ret * 100, tan.exp_ret * 100],
        }
    )
    _table(ws, pts, TOP, 4)
    ch = _dress(ScatterChart(), risk, ret)
    _add(ch, ws, 1, 2, TOP + 1, last, "Frontier", BLUE, True)
    _add(ch, ws, 5, 6, TOP + 1, TOP + 1, "Index weights", INK, False)
    _add(ch, ws, 5, 6, TOP + 2, TOP + 2, "Best Sharpe", ORANGE, False)
    ws.add_chart(ch, "D9")

    ws = _sheet(wb, "CAL", "Capital allocation line: cash mixed with the best-Sharpe portfolio.")
    far = max(tan.sigma, float(f["sigma"].max())) * 100
    _table(ws, pd.DataFrame({risk: [0.0, far], ret: [0.0, far * tan.sharpe]}))
    cal = cal_allocations(tan, 0.0, s.risk_aversion_clients)
    who = pd.DataFrame(
        {
            "Risk aversion": cal["A"],
            "In stocks %": cal["y_star"] * 100,
            risk: cal["sigma"] * 100,
            ret: cal["exp_ret"] * 100,
        }
    )
    end_row = _table(ws, who, TOP, 4)
    ch = _dress(ScatterChart(), risk, ret)
    _add(ch, ws, 1, 2, TOP + 1, TOP + 2, "Capital allocation line", INK, True)
    _add(ch, ws, 6, 7, TOP + 1, end_row, "Clients by risk aversion", ORANGE, False)
    ws.add_chart(ch, "D10")

    avg, prem = wide[names].mean() * 1200, float(mkt.mean() * 1200)
    ws = _sheet(
        wb,
        "SML",
        "Security market line: average return against beta. Rising is how many of today's members "
        "got in, so most sit above the line.",
    )
    mean = "Average return above cash, % a year"
    t = pd.DataFrame(
        {
            "Stock": names,
            "Beta": sc.loc[names, "beta"],
            mean: avg,
            "CAPM": sc.loc[names, "beta"] * prem,
        }
    ).sort_values("Beta")
    last = _table(ws, t)
    ch = _dress(ScatterChart(), "Beta", mean)
    _add(ch, ws, 2, 3, TOP + 1, last, "Stocks", BLUE, False)
    _add(ch, ws, 2, 4, TOP + 1, last, "CAPM", INK, True)
    ws.add_chart(ch, "F4")

    big = str(x.w_mkt.idxmax())
    r = sc.loc[big]
    ws = _sheet(
        wb, "SCL", f"{big}: security characteristic line of the largest stock in the index."
    )
    y = wide[big].dropna()
    m = mkt.loc[y.index]
    t = pd.DataFrame({"Month": [f"{d:%Y-%m}" for d in y.index], "Index above cash %": m * 100})
    t["Stock above cash %"] = y.to_numpy() * 100
    t = t.sort_values("Index above cash %")
    t["Fitted %"] = r["alpha"] * 100 + r["beta"] * t["Index above cash %"]
    last = _table(ws, t)
    fit = {
        "beta": r["beta"],
        "alpha a month %": r["alpha"] * 100,
        "t of alpha": r["t_alpha"],
        "R squared": r["r2"],
        "months": int(r["n"]),
    }
    _table(ws, pd.DataFrame({"Fit": list(fit), "Value": list(fit.values())}, dtype=object), TOP, 6)
    ch = _dress(ScatterChart(), "Index above cash, % a month", "Stock above cash, % a month")
    _add(ch, ws, 2, 3, TOP + 1, last, "One month", BLUE, False)
    _add(ch, ws, 2, 4, TOP + 1, last, "Fitted line", INK, True)
    ws.add_chart(ch, "F12")

    where, views = _views(con, day, names)
    ws = _sheet(wb, "Black-Litterman", f"What the views do to expected returns. From {where}.")
    post = book_mu(x.mu, x.cov, [to_viewspec(v) for v in views], s.tau)
    move = (post - x.mu).abs().sort_values(ascending=False).head(10).index
    t = {"Stock": list(move), "Before %": x.mu[move] * 100, "After %": post[move] * 100}
    last = _table(ws, pd.DataFrame(t))
    said = pd.DataFrame(
        [
            [
                v.analyst,
                ", ".join(v.long),
                ", ".join(v.short),
                v.q * 100,
                v.horizon_months,
                v.confidence,
            ]
            for v in views
        ],
        columns=["From", "Long", "Short", "Expected %", "Months", "Confidence"],
    )
    _table(ws, said, last + 3)
    ch = _dress(BarChart(), None, ret)
    ch.gapWidth = 60
    ch.add_data(
        Reference(ws, min_col=2, max_col=3, min_row=TOP, max_row=last), titles_from_data=True
    )
    ch.set_categories(Reference(ws, min_col=1, min_row=TOP + 1, max_row=last))
    for one, colour in zip(ch.series, (BLUE, ORANGE), strict=True):
        one.graphicalProperties.solidFill = colour
    ws.add_chart(ch, "E4")

    out = out_dir or s.path(s.reports_dir)
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"ic_pack_{month}.xlsx"
    wb.save(p)
    return p
