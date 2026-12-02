"""NAV of every book against the index, what they hold, and the backtest."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from efc.backtest.ablation import OUT
from efc.interfaces import queries, ui

con = ui.page("Fund", "Every book starts with the same paper money on the same day.")

nav = queries.nav_index(con)
st.subheader("Live record")
if nav.empty:
    ui.empty("No book has traded yet. The first decisions are due on the evening of 31 Dec 2026.")
else:
    fig = go.Figure()
    marks = "lines+markers" if len(nav) < 10 else "lines"
    for b in nav.columns:
        line = dict(color=ui.BOOK_COLOURS[b], width=2, dash="dot" if b == "A" else "solid")
        label = f"{b} · {queries.BOOK_NAMES[b]}"
        fig.add_trace(go.Scatter(x=nav.index, y=nav[b], name=label, mode=marks, line=line))
    fig.update_layout(hovermode="x unified", yaxis_title="100 = start, after costs")
    ui.chart(fig, nav.round(2))
    s = queries.since_start(nav)
    out = pd.DataFrame(
        {
            "Book": [f"{b} · {queries.BOOK_NAMES[b]}" for b in s.index],
            "Return %": s["return"].to_numpy() * 100,
            "Gap to index %": s["against_index"].to_numpy() * 100,
            "Worst fall %": s["worst_fall"].to_numpy() * 100,
        }
    )
    ui.table(out, {c: "%.2f" for c in out.columns[1:]})
    st.caption(
        f"{len(nav) - 1} sessions so far. Risk-adjusted measures appear in the monthly factsheets "
        "after six months. The index leaves out dividends until a total-return file is loaded."
    )

    st.subheader("Holdings")
    book = st.selectbox("Book", [b for b in nav.columns if b != "A"])
    h = queries.holdings(con, book)
    if h.empty:
        ui.empty("This book holds only cash.")
    else:
        st.caption(f"At the close of {h['date'][0]:%d %b %Y}. The rest is cash.")
        h = h.assign(weight=h["weight"] * 100)[["symbol", "sector", "weight"]]
        h.columns = ["Stock", "Sector", "Weight %"]
        ui.table(h, {"Weight %": "%.2f"})

st.subheader("Backtest")
p = OUT / "ablation_table.csv"
if p.exists():
    t = pd.read_csv(p)
    t = t.assign(
        book=t["book"].map(lambda b: f"{b} · {queries.BOOK_NAMES[b]}"),
        jensen_alpha=t["jensen_alpha"] * 100,
        max_drawdown=t["max_drawdown"] * 100,
    )
    keep = {
        "window": "Period",
        "book": "Book",
        "growth_of_1": "Growth of 1",
        "sharpe": "Sharpe",
        "jensen_alpha": "Alpha a year %",
        "t_alpha": "t of alpha",
        "max_drawdown": "Maximum drawdown %",
        "deflated_sharpe": "Deflated Sharpe",
    }
    ui.table(t[list(keep)].rename(columns=keep), {c: "%.2f" for c in list(keep.values())[2:]})
    st.caption(
        "After costs. The index leaves out dividends, which flatters the books by roughly 1.2–1.5% "
        "a year. No lead over the index is distinguishable from luck: see backtests/results.md."
    )
else:
    ui.empty("Run `uv run efc backtest ablation` to fill this table.")
