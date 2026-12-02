"""Shared look and access for the app's pages."""

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from efc import DISCLAIMER
from efc.interfaces import store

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


@st.cache_resource(max_entries=1)
def _open(path: str):
    return store.open_read_only(Path(path))


def page(title: str, lead: str = ""):
    """Start a page: title, disclaimer, and the read-only connection."""
    st.set_page_config(page_title=f"{title} · Efficient Frontier Capital", layout="wide")
    st.title(title)
    st.caption(DISCLAIMER)
    if lead:
        st.markdown(lead)
    again = st.sidebar.button("Reload data", help="Take a new copy of the database")
    path, note = store.current(refresh=again)
    if note:
        st.info(note)
    return _open(str(path)).cursor()


def chart(fig: go.Figure, data: pd.DataFrame | None = None, height: int = 380) -> None:
    """Draw a figure in the house style, with its numbers one click away."""
    fig.update_layout(
        height=height,
        margin=dict(l=64, r=16, t=40, b=56),
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font=dict(color=INK, size=13, family="Source Sans, Segoe UI, sans-serif"),
        legend=dict(orientation="h", y=1.08, x=0, title=None),
        bargap=0.35,
        bargroupgap=0.08,
    )
    look = dict(gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID, automargin=True)
    fig.update_xaxes(**look)
    fig.update_yaxes(**look)
    st.plotly_chart(fig, theme=None, config={"displaylogo": False})
    if data is not None:
        with st.expander("Numbers"):
            st.dataframe(data)


def table(df: pd.DataFrame, formats: dict[str, str] | None = None) -> None:
    cfg = {c: st.column_config.NumberColumn(format=f) for c, f in (formats or {}).items()}
    st.dataframe(df, column_config=cfg, hide_index=True)


def empty(text: str) -> None:
    st.info(text)
