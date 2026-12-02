"""The theory on live data: SCL, SML, frontier, CAL, and what a view does to expected returns."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from efc.config import get_settings
from efc.interfaces import queries, ui
from efc.portfolio.black_litterman import ViewSpec
from efc.portfolio.cal import cal_allocations
from efc.portfolio.frontier import frontier
from efc.portfolio.strategy_b import b_inputs
from efc.portfolio.tangency import stats, tangency
from efc.quant.scl import excess_panel, run_scl
from efc.views.to_bl import book_mu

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
fig = go.Figure(
    go.Scatter(
        x=beta,
        y=avg,
        mode="markers",
        name="Stocks",
        text=names,
        marker=dict(color=ui.BLUE, size=9, line=dict(color="#ffffff", width=1)),
        hovertemplate="%{text}: beta %{x:.2f}, %{y:.1f}% a year<extra></extra>",
    )
)
g = np.array([0, float(beta.max()) * 1.05])
fig.add_trace(
    go.Scatter(x=g, y=g * prem, mode="lines", name="CAPM", line=dict(color=ui.INK, width=2))
)
fig.update_layout(xaxis_title="Beta", yaxis_title="Average return above cash, % a year")
ui.chart(fig, pd.DataFrame({"beta": beta, "return": avg}).round(3))

st.subheader("The efficient frontier and the capital allocation line")
f, tan = curve(day, x)
bench = stats(x.w_mkt, x.mu, x.cov, 0.0)
fig = go.Figure(
    go.Scatter(
        x=f["sigma"] * 100,
        y=f["target"] * 100,
        mode="lines",
        name="Frontier within the limits",
        line=dict(color=ui.BLUE, width=2),
    )
)
end = float(f["sigma"].max()) * 100
fig.add_trace(
    go.Scatter(
        x=[0, end],
        y=[0, end * tan.sharpe],
        mode="lines",
        name="Capital allocation line",
        line=dict(color=ui.INK, width=1, dash="dot"),
    )
)
marks = (
    ("Index weights", bench, ui.INK, "bottom right"),
    ("Best Sharpe", tan, ui.ORANGE, "top left"),
)
for label, p, colour, spot in marks:
    fig.add_trace(
        go.Scatter(
            x=[p.sigma * 100],
            y=[p.exp_ret * 100],
            mode="markers+text",
            name=label,
            text=[label],
            textposition=spot,
            marker=dict(color=colour, size=11),
            showlegend=False,
        )
    )
fig.update_layout(xaxis_title="Risk, % a year", yaxis_title="Expected return above cash, % a year")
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
post = book_mu(x.mu, x.cov, [ViewSpec("absolute", [on], [], q * 4 / 100, conf / 100)], s.tau)
move = (post - x.mu).abs().sort_values(ascending=False).head(10).index
d = pd.DataFrame({"before": x.mu[move] * 100, "after": post[move] * 100})
fig = go.Figure(
    [
        go.Bar(x=d.index, y=d["before"], name="Before the view", marker_color=ui.BLUE),
        go.Bar(x=d.index, y=d["after"], name="After the view", marker_color=ui.ORANGE),
    ]
)
fig.update_layout(yaxis_title="Expected return above cash, % a year", barmode="group")
ui.chart(fig, d.round(2))
st.caption("The ten stocks that move most. Related stocks move too, through the covariances.")
