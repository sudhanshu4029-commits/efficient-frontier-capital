"""Every human and AI view, its evidence, and the case against it."""

import streamlit as st

from efc.interfaces import queries, ui

con = ui.page(
    "Views and debate",
    "No source, no view. Each one shows its quote and what the devil's advocate said. The momentum "
    "view is a fixed rule, computed at each decision, so it is not listed.",
)

v = queries.stored_views(con)
if v.empty:
    ui.empty("No view has been saved yet.")
else:
    a, b = st.columns(2)
    who = a.multiselect("From", sorted(v["source_type"].unique()))
    state = b.multiselect("Status", sorted(v["status"].unique()))
    shown = v[
        v["source_type"].isin(who or v["source_type"]) & v["status"].isin(state or v["status"])
    ]
    st.caption(f"{len(shown)} of {len(v)} views, newest first; the first 50 are shown.")
    for r in shown.head(50).itertuples():
        side = ", ".join(r.long) + (f" over {', '.join(r.short)}" if r.short else "")
        head = f"{side}: {r.expected:+.1%} over {r.months} months · {r.by} · {r.status}"
        with st.expander(head, expanded=len(shown) <= 5):
            st.markdown(
                f"{r.why}\n\nEntered {r.as_of:%d %b %Y %H:%M} IST. Confidence {r.confidence:.0%}, "
                f"chance of being right {r.p_hit:.0%}."
            )
            for s in r.sources:
                if s["url"]:
                    st.markdown(f"> {s['quote']}\n\n[{s['title']}]({s['url']})")
            st.markdown(f"**Against it.** {r.counter_case or 'No challenge on file.'}")
