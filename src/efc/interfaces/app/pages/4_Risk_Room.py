"""Risk of each live book. It reports and flags; the limits themselves sit in the decision."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from efc.config import get_settings
from efc.interfaces import queries, ui
from efc.risk.monitor import monitor

con = ui.page(
    "Risk room",
    "Measured on today's drifted weights. A breach is information: the next decision fixes it.",
)

SCENARIOS = {
    "gfc_2008": "Crisis of 2008",
    "taper_2013": "Taper scare, 2013",
    "covid_2020": "Covid, 2020",
    "sector_shock": "Largest sector −20%",
}
lim = get_settings().limits
books = queries.live_books(con)
if not books:
    ui.empty("No book holds anything yet, so there is no risk to measure.")
else:
    book = st.selectbox("Book", books, format_func=lambda b: f"{b} · {queries.BOOK_NAMES[b]}")
    r = monitor(con, book, queries.last_date(con))
    if r is None:
        ui.empty("This book holds only cash.")
    else:
        c = st.columns(4)
        c[0].metric("Bad month, 1 in 20 (history)", f"{r.var_h:.1%}")
        c[1].metric("Bad month, 1 in 20 (normal)", f"{r.var_p:.1%}")
        c[2].metric("Below its peak", f"{r.drawdown:.1%}")
        c[3].metric("Five largest", f"{sum(r.top5.values()):.0%}")
        if r.breaches:
            st.warning("Flags: " + "; ".join(r.breaches))
        else:
            st.markdown("No limit is breached.")

        left, right = st.columns(2)
        with left:
            st.subheader("Sector weights")
            s = sorted(r.sector_weights.items(), key=lambda x: x[1])
            fig = go.Figure(
                go.Bar(
                    x=[v * 100 for _, v in s],
                    y=[k for k, _ in s],
                    orientation="h",
                    marker_color=ui.BLUE,
                    hovertemplate="%{y}: %{x:.1f}%<extra></extra>",
                )
            )
            fig.add_vline(
                x=lim.max_sector * 100,
                line=dict(color=ui.INK, dash="dot", width=1),
                annotation=dict(text="limit", yref="paper", y=1.06, showarrow=False),
            )
            fig.update_layout(xaxis_title="% of the stocks held")
            ui.chart(fig, pd.DataFrame(s[::-1], columns=["sector", "weight"]))
        with right:
            st.subheader("Stress tests")
            s = sorted(r.stress.items(), key=lambda x: -x[1])
            fig = go.Figure(
                go.Bar(
                    x=[v * 100 for _, v in s],
                    y=[SCENARIOS.get(k, k) for k, _ in s],
                    orientation="h",
                    marker_color=ui.BLUE,
                    hovertemplate="%{y}: %{x:.1f}%<extra></extra>",
                )
            )
            fig.update_layout(xaxis_title="% of the fund")
            ui.chart(fig, pd.DataFrame(s[::-1], columns=["scenario", "loss"]))

        if r.factor_exposures:
            st.subheader("Factor exposures")
            f = r.factor_exposures
            names = {"mkt": "Market", "smb": "Small size", "hml": "Value", "wml": "Momentum"}
            c = st.columns(4)
            for col, (k, label) in zip(c, names.items(), strict=True):
                col.metric(label, f"{f[k]:+.2f}")
            st.caption(
                "From today's weights on past returns, to the last month of the factor file."
            )
