"""Every committee decision, with its memo."""

import streamlit as st

from efc.config import get_settings
from efc.interfaces import queries, showcase, ui

con = ui.page("Committee archive", "What each book decided, what was vetoed, and the memo.")

d = queries.committee(con)
if d.empty:
    ui.empty("The committee has not met yet. Its first meeting is on 31 Dec 2026.")
else:
    d.columns = ["Date", "Book", "Outcome", "Names", "Veto, hold or limit eased"]
    ui.table(d)

s = get_settings()
memos = sorted((s.path(s.reports_dir) / "ic").glob("*.md"), reverse=True)
if showcase.enabled():
    memos = []  # they name stocks and quote views
if memos:
    st.subheader("Memos")
    pick = st.selectbox("Meeting", memos, format_func=lambda p: p.stem)
    st.markdown(pick.read_text(encoding="utf-8"))
