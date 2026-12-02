"""How good are the calls, by source."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from efc.interfaces import queries, ui
from efc.views.scorecard import BUCKETS, score_views

con = ui.page(
    "Scorecard",
    "Each view is scored once, when its horizon ends. A hit means the realised return had the sign "
    "that was predicted.",
)

t = score_views(con, queries.last_date(con))
if t.empty:
    waiting = con.execute("select count(*) from views where status = 'active'").fetchall()[0][0]
    ui.empty(f"No view has finished yet. {waiting} are still running.")
else:
    s = t.reset_index()
    show = s[["source_type", "analyst", "n", "unscored", "hit_rate", "brier", "mean_q"]].copy()
    show["mean_realised"] = s["mean_realised"]
    for c in ("hit_rate", "mean_q", "mean_realised"):
        show[c] = show[c].astype(float) * 100
    show.columns = [
        "Source",
        "Analyst",
        "Scored",
        "Could not be scored",
        "Hit rate %",
        "Brier score",
        "Predicted %",
        "Realised %",
    ]
    ui.table(
        show,
        {"Hit rate %": "%.0f", "Brier score": "%.3f", "Predicted %": "%.1f", "Realised %": "%.1f"},
    )
    st.caption(
        "Brier score: 0 is perfect, 0.25 is a coin toss. With fewer than about 30 scored views, a "
        "hit rate says very little."
    )
    st.subheader("Do stated chances match results?")
    pick = st.selectbox("Source", range(len(s)), format_func=lambda i: s["analyst"][i])
    rows, every = [], [f"{lo:.0%}–{hi:.0%}" for lo, hi in BUCKETS]
    for lo, hi in BUCKETS:
        n = s[f"n {lo:.1f}-{hi:.1f}"][pick]
        if n:
            hit = float(s[f"hit {lo:.1f}-{hi:.1f}"][pick])
            rows.append({"said": f"{lo:.0%}–{hi:.0%}", "happened": hit * 100, "views": int(n)})
    if rows:
        d = pd.DataFrame(rows)
        fig = go.Figure(
            go.Bar(
                x=d["said"],
                y=d["happened"],
                marker_color=ui.BLUE,
                customdata=d["views"],
                hovertemplate="Said %{x}: right %{y:.0f}% of %{customdata} views<extra></extra>",
            )
        )
        fig.update_layout(
            xaxis_title="Stated chance of being right",
            yaxis_title="% that were right",
            yaxis_range=[0, 100],
            xaxis=dict(
                range=[-0.5, len(BUCKETS) - 0.5], categoryorder="array", categoryarray=every
            ),
        )
        ui.chart(fig, d)
