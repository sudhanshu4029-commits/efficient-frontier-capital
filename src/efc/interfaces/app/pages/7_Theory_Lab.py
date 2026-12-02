"""The theory on live data: SCL, SML, frontier, CAL, and what a view does to expected returns."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from efc.config import get_settings
from efc.interfaces import charts, queries, ui
from efc.portfolio.cal import cal_allocations
from efc.portfolio.frontier import frontier
from efc.portfolio.strategy_b import b_inputs
from efc.portfolio.tangency import stats, tangency
from efc.quant.scl import excess_panel, run_scl

con = ui.page("Theory lab", "The textbook charts, drawn from the same numbers the fund uses.")
s = get_settings()
day = queries.last_date(con)


@st.cache_data(show_spinner="Estimating from 60 months of returns")
def inputs(day, _con):
    x = b_inputs(_con, day, s)
    sc = run_scl(_con, day, s.window_months, s.min_obs_months)
    wide, mkt = excess_panel(_con, day, s.window_months)
    return x, sc, wide, mkt


@st.cache_data(show_spinner="Solving the frontier")
def curve(day, _x):
    f = frontier(_x.mu, _x.cov, _x.sectors, s.limits)
    return f, tangency(_x.mu, _x.cov, 0.0, _x.sectors, s.limits)


x, sc, wide, mkt = inputs(day, con)
if x is None:
    ui.empty("Not enough price history to estimate anything yet.")
    st.stop()
names = list(x.cov.index)

st.subheader("One stock against the market (security characteristic line)")
sym = st.selectbox("Stock", names)
r = sc.loc[sym]
y = wide[sym].dropna() * 100
m = mkt.loc[y.index] * 100
grid = np.array([m.min(), m.max()])
fig = go.Figure(
    go.Scatter(
        x=m,
        y=y,
        mode="markers",
        name="One month",
        marker=dict(color=ui.BLUE, size=9, line=dict(color="#ffffff", width=1)),
        hovertemplate="Market %{x:.1f}%, stock %{y:.1f}%<extra></extra>",
    )
)
fig.add_trace(
    go.Scatter(
        x=grid,
        y=r["alpha"] * 100 + r["beta"] * grid,
        mode="lines",
        name="Fitted line",
        line=dict(color=ui.INK, width=2),
    )
)
fig.update_layout(
    xaxis_title="Index above cash, % a month", yaxis_title=f"{sym} above cash, % a month"
)
ui.chart(fig)
st.markdown(
    f"Beta **{r['beta']:.2f}**, alpha {r['alpha']:.2%} a month (t = {r['t_alpha']:.1f}), "
    f"R² {r['r2']:.0%}, {int(r['n'])} months."
)

st.subheader("Does more beta pay? (security market line)")
avg = wide[names].mean() * 1200
beta = sc.loc[names, "beta"]
prem = float(mkt.mean() * 1200)
fig = charts.sml(beta, avg, prem)
ui.chart(fig, pd.DataFrame({"beta": beta, "return": avg}).round(3))
st.caption(
    "These are today's index members. Rising is how many of them got in, so most sit above the "
    "line."
)

st.subheader("The efficient frontier and the capital allocation line")
f, tan = curve(day, x)
bench = stats(x.w_mkt, x.mu, x.cov, 0.0)
fig = charts.frontier_cal(f, tan, bench)
ui.chart(fig)
cal = cal_allocations(tan, 0.0, s.risk_aversion_clients)
cal = pd.DataFrame(
    {
        "Risk aversion": cal["A"],
        "In stocks %": cal["y_star"] * 100,
        "Expected above cash %": cal["exp_ret"] * 100,
        "Risk %": cal["sigma"] * 100,
    }
)
ui.table(cal, {c: "%.1f" for c in cal.columns[1:]})
st.caption(
    "Expected returns here are the ones that would make the index the best portfolio, not a "
    "forecast. "
    "That is why the two points almost coincide: only a view can pull them apart."
)

st.subheader("What a view does (Black–Litterman)")
st.markdown("Try one. Nothing is saved, and no book is changed.")
a, b, c = st.columns(3)
on = a.selectbox("View on", names, key="bl")
q = b.slider("Extra return, % over 3 months", -8.0, 8.0, 4.0, 0.5)
conf = c.slider("Confidence, %", 5, 100, 50, 5)
d = charts.view_effect(x, on, q / 100, conf / 100, s.tau)
fig = charts.before_after(d)
ui.chart(fig, d.round(2))
st.caption("The ten stocks that move most. Related stocks move too, through the covariances.")
