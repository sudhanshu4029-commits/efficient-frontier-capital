"""The charts that more than one place draws: the app's pages and the images for posts."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from efc import DISCLAIMER
from efc.config import get_settings
from efc.interfaces import queries

# Colour follows the book, never its rank. The index is ink, not a colour.
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE = "#257de0", "#f47230"
BOOK_COLOURS = {
    "A": INK,
    "B": BLUE,
    "C": ORANGE,
    "E": "#00b894",
    "H": "#f2a600",
    "HE": "#ee7fac",
}
FONT = "Source Sans, Segoe UI, sans-serif"


def style(fig: go.Figure) -> go.Figure:
    fig.update_layout(
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font=dict(color=INK, size=13, family=FONT),
        legend=dict(orientation="h", y=1.08, x=0, title=None),
        bargap=0.35,
        bargroupgap=0.08,
    )
    look = dict(gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID, automargin=True)
    fig.update_xaxes(**look)
    fig.update_yaxes(**look)
    return fig


def book_lines(wide: pd.DataFrame, yaxis: str) -> go.Figure:
    """One line per book; the index is dotted ink."""
    fig = go.Figure()
    marks = "lines+markers" if len(wide) < 10 else "lines"
    for b in wide.columns:
        line = dict(color=BOOK_COLOURS[b], width=2, dash="dot" if b == "A" else "solid")
        label = f"{b} · {queries.BOOK_NAMES[b]}"
        fig.add_trace(go.Scatter(x=wide.index, y=wide[b], name=label, mode=marks, line=line))
    fig.update_layout(hovermode="x unified", yaxis_title=yaxis)
    return fig


def growth(paths: pd.DataFrame) -> go.Figure:
    """Backtest NAVs of the longest window, starting from 1."""
    first = paths.groupby("window")["month_end"].min().idxmin()
    p = paths[paths["window"] == first]
    w = p.pivot(index="month_end", columns="book", values="nav_net")
    start = w.index[0] - pd.offsets.MonthEnd(1)
    return book_lines(
        pd.concat([pd.DataFrame(1.0, index=[start], columns=w.columns), w]), "Growth of 1"
    )


def sml(beta: pd.Series, avg: pd.Series, prem: float) -> go.Figure:
    fig = go.Figure(
        go.Scatter(
            x=beta,
            y=avg,
            mode="markers",
            name="Stocks",
            text=list(beta.index),
            marker=dict(color=BLUE, size=9, line=dict(color="#ffffff", width=1)),
            hovertemplate="%{text}: beta %{x:.2f}, %{y:.1f}% a year<extra></extra>",
        )
    )
    g = np.array([0, float(beta.max()) * 1.05])
    fig.add_trace(
        go.Scatter(x=g, y=g * prem, mode="lines", name="CAPM", line=dict(color=INK, width=2))
    )
    fig.update_layout(xaxis_title="Beta", yaxis_title="Average return above cash, % a year")
    return fig


def frontier_cal(f: pd.DataFrame, tan, bench) -> go.Figure:
    """The frontier within the limits, the capital allocation line, and the index."""
    fig = go.Figure(
        go.Scatter(
            x=f["sigma"] * 100,
            y=f["target"] * 100,
            mode="lines",
            name="Frontier within the limits",
            line=dict(color=BLUE, width=2),
        )
    )
    end = float(f["sigma"].max()) * 100
    fig.add_trace(
        go.Scatter(
            x=[0, end],
            y=[0, end * tan.sharpe],
            mode="lines",
            name="Capital allocation line",
            line=dict(color=INK, width=1, dash="dot"),
        )
    )
    marks = (
        ("Index weights", bench, INK, "bottom right"),
        ("Best Sharpe", tan, ORANGE, "top left"),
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
    fig.update_layout(
        xaxis_title="Risk, % a year", yaxis_title="Expected return above cash, % a year"
    )
    return fig


def before_after(d: pd.DataFrame) -> go.Figure:
    """Expected returns (columns before, after; in %) around one view."""
    fig = go.Figure(
        [
            go.Bar(x=d.index, y=d["before"], name="Before the view", marker_color=BLUE),
            go.Bar(x=d.index, y=d["after"], name="After the view", marker_color=ORANGE),
        ]
    )
    fig.update_layout(yaxis_title="Expected return above cash, % a year", barmode="group")
    return fig


def view_effect(x, name: str, q: float, confidence: float, tau: float) -> pd.DataFrame:
    """The ten expected returns (%) that a view on `name` moves most. `q` is over 3 months."""
    from efc.portfolio.black_litterman import ViewSpec
    from efc.views.to_bl import book_mu

    post = book_mu(x.mu, x.cov, [ViewSpec("absolute", [name], [], q * 4, confidence)], tau)
    move = (post - x.mu).abs().sort_values(ascending=False).head(10).index
    return pd.DataFrame({"before": x.mu[move] * 100, "after": post[move] * 100})


def sector_bars(weights: dict[str, float], limit: float) -> go.Figure:
    """`OTHER` exists only in showcase mode: small sectors together, to which no limit applies."""
    s = sorted(weights.items(), key=lambda x: x[1])
    fig = go.Figure(
        go.Bar(
            x=[v * 100 for _, v in s],
            y=["Small sectors together" if k == "OTHER" else k for k, _ in s],
            orientation="h",
            marker_color=[MUTED if k == "OTHER" else BLUE for k, _ in s],
            hovertemplate="%{y}: %{x:.1f}%<extra></extra>",
        )
    )
    fig.add_vline(
        x=limit * 100,
        line=dict(color=INK, dash="dot", width=1),
        annotation=dict(text="limit for one sector", yref="paper", y=1.06, showarrow=False),
    )
    fig.update_layout(xaxis_title="% of the stocks held")
    return fig


def showcase_set(con, paths: pd.DataFrame | None) -> dict[str, tuple[str, str, go.Figure]]:
    """File name → (title, note, figure), from a masked database."""
    from efc.portfolio.frontier import frontier
    from efc.portfolio.strategy_b import b_inputs
    from efc.portfolio.tangency import stats, tangency
    from efc.quant.scl import excess_panel, run_scl
    from efc.risk.monitor import monitor

    s, day, out = get_settings(), queries.last_date(con), {}
    if paths is not None and len(paths):
        out["backtest_growth"] = (
            "Nifty 100 backtest: theory and momentum against the index, after costs",
            "The index leaves out dividends, which flatters the books by roughly 1.2–1.5% a year. "
            "No lead over it is distinguishable from luck.",
            growth(paths),
        )
    nav = queries.nav_index(con)
    if len(nav) > 1:
        note = f"Paper trades, after costs, to {nav.index[-1]:%d %b %Y}."
        fig = book_lines(nav, "100 = start, after costs")
        out["live_record"] = ("Live paper record of every book", note, fig)
    x = b_inputs(con, day, s)
    if x is None:
        return out
    when = f"60 months of returns to {day:%b %Y}."
    names = list(x.cov.index)
    wide, mkt = excess_panel(con, day, s.window_months)
    sc = run_scl(con, day, s.window_months, s.min_obs_months)
    fig = sml(sc.loc[names, "beta"], wide[names].mean() * 1200, float(mkt.mean() * 1200))
    note = f"Today's members, {when} Rising is how many of them got in, so most sit above the line."
    out["security_market_line"] = ("Does more beta pay?", note, fig)
    tan = tangency(x.mu, x.cov, 0.0, x.sectors, s.limits)
    fig = frontier_cal(
        frontier(x.mu, x.cov, x.sectors, s.limits), tan, stats(x.w_mkt, x.mu, x.cov, 0.0)
    )
    note = f"Expected returns are the ones that make the index optimal, not a forecast. {when}"
    out["efficient_frontier"] = ("The efficient frontier within the fund's limits", note, fig)
    note = "An invented view: +4% over 3 months, 50% confidence. The ten stocks that move most."
    fig = before_after(view_effect(x, names[0], 0.04, 0.5, s.tau))
    out["black_litterman"] = (f"What one view on {names[0]} does to expected returns", note, fig)
    books = queries.live_books(con)
    if books:
        r = monitor(con, books[0], day)
        if r is not None:
            fig = sector_bars(r.sector_weights, s.limits.max_sector)
            title = f"Sector weights of book {books[0]}"
            note = f"At the close of {day:%d %b %Y}. Weights drift between decisions."
            out["sector_weights"] = (title, note, fig)
    return out


def for_image(fig: go.Figure, title: str, note: str, banner: str) -> go.Figure:
    """Lay a figure out as a stand-alone image, with the notes and disclaimer printed on it."""
    style(fig)
    foot = dict(xref="paper", yref="paper", x=0, xanchor="left", showarrow=False, align="left")
    small = dict(size=14, color=MUTED)
    fig.add_annotation(text=note, y=-0.17, yanchor="top", font=small, **foot)
    fig.add_annotation(text=banner, y=-0.22, yanchor="top", font=small, **foot)
    fig.add_annotation(text=DISCLAIMER, y=-0.27, yanchor="top", font=small, **foot)
    fig.update_layout(
        title=dict(text=title, x=0.03, font=dict(size=24)),
        font=dict(size=16),
        margin=dict(l=80, r=40, t=110, b=170),
        legend=dict(y=1.1),
    )
    return fig
