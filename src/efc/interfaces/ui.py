"""Shared look and access for the app's pages."""

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from efc import DISCLAIMER
from efc.interfaces import charts, showcase, store
from efc.interfaces.charts import BLUE, BOOK_COLOURS, INK, ORANGE

__all__ = ["BLUE", "BOOK_COLOURS", "INK", "ORANGE", "chart", "empty", "page", "table"]


@st.cache_resource(max_entries=1)
def _open(path: str):
    return store.open_read_only(Path(path))


def page(title: str, lead: str = ""):
    """Start a page: title, disclaimer, and the read-only connection."""
    st.set_page_config(page_title=f"{title} · Efficient Frontier Capital", layout="wide")
    st.title(title)
    st.caption(DISCLAIMER)
    if showcase.enabled():
        st.warning(showcase.BANNER)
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
    )
    charts.style(fig)
    st.plotly_chart(fig, theme=None, config={"displaylogo": False})
    if data is not None:
        with st.expander("Numbers"):
            st.dataframe(data)


def table(df: pd.DataFrame, formats: dict[str, str] | None = None) -> None:
    cfg = {c: st.column_config.NumberColumn(format=f) for c, f in (formats or {}).items()}
    st.dataframe(df, column_config=cfg, hide_index=True)


def empty(text: str) -> None:
    st.info("Nothing here is old enough to show yet." if showcase.enabled() else text)
