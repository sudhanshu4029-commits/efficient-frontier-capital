"""Covered companies, their files, the thesis tracker, and the form to add a view."""

from datetime import datetime, time

import streamlit as st

from efc.config import ROOT
from efc.interfaces import queries, showcase, store, ui
from efc.live.calendar import now_ist
from efc.research.thesis import PRIVATE, load_coverage, load_thesis

con = ui.page("Research", "The companies I cover, and where my views enter the fund.")

st.subheader("Coverage")
cov = load_coverage()
if showcase.enabled():
    # Revenue or a file name would give a company away, so only the sectors are shown.
    st.markdown("\n".join(f"- {k}: {len(v)} companies" for k, v in cov.items()))
    st.markdown(
        "For each: an Excel model built from reported accounts, reverse DCF, peers, a thesis with "
        "kill criteria, and a tracker that checks every quarterly result against it."
    )
    st.stop()
t = queries.coverage_table(con, cov)
t["ebitda_margin"] = t["ebitda_margin"] * 100
t.columns = [
    "Symbol",
    "Company",
    "Sector",
    "Year",
    "Revenue ₹ cr",
    "EBITDA margin %",
    "Net profit ₹ cr",
]
ui.table(t, {"Revenue ₹ cr": "%.0f", "EBITDA margin %": "%.1f", "Net profit ₹ cr": "%.0f"})

st.subheader("Files and thesis")
sym = st.selectbox("Company", [s for names in cov.values() for s in names])
folder = PRIVATE / sym
files = sorted(p.name for p in folder.glob("*") if p.is_file()) if folder.exists() else []
where = folder.relative_to(ROOT) if folder.is_relative_to(ROOT) else folder
st.markdown(f"In `{where}`: {', '.join(files)}" if files else "No files yet.")
if (folder / "thesis.yaml").exists():
    th = load_thesis(sym)
    st.markdown(f"**Thesis.** {th.thesis}\n\n**Where I differ.** {th.variant_view}")
    for c in th.catalysts:
        st.markdown(f"- {c.date:%d %b %Y}: {c.description}")
    for k in th.kill_criteria:
        st.markdown(f"- I am wrong if `{k.item} {k.op} {k.value}` for {k.periods} periods")
else:
    ui.empty("No thesis yet. Copy config/thesis.example.yaml to this folder and write your own.")
alerts = con.execute(
    "select as_of, symbol, kind, detail from alerts order by as_of desc limit 20"
).df()
if len(alerts):
    st.markdown("**Alerts**")
    ui.table(alerts)

st.subheader("Add a view")
st.markdown(
    "Books H and HE use it from their next decision. The time of entry is set by the system, and a "
    "saved view can't be edited, only replaced."
)
names = [r[0] for r in con.execute("select symbol from universe order by 1").fetchall()]
with st.form("view", clear_on_submit=False):
    a, b = st.columns(2)
    long = a.multiselect("Will do better", names)
    short = b.multiselect("Than these (leave empty for a view on one side only)", names)
    a, b, c, d = st.columns(4)
    q = a.number_input("By how much, % over the horizon", -20.0, 20.0, 3.0, 0.5)
    months = b.number_input("Horizon, months", 1, 24, 3)
    conf = c.slider("Confidence (sets the size)", 0, 100, 30, 5)
    p_hit = d.slider("Chance you are right (scored later)", 0, 100, 60, 5)
    why = st.text_area("Why")
    url = st.text_input("Source link")
    a, b = st.columns(2)
    title = a.text_input("Source title")
    day = b.date_input("Published on", now_ist().date())
    quote = st.text_area("Quote from the source (up to 300 characters)", max_chars=300)
    if st.form_submit_button("Save view"):
        missing = [
            label
            for label, x in (
                ("a company", long),
                ("a reason", why.strip()),
                ("a source link", url.strip()),
                ("a quote", quote.strip()),
            )
            if not x
        ]
        if missing:
            st.error(f"Still needed: {', '.join(missing)}.")
        elif not url.startswith(("http://", "https://")):
            st.error("The source link must start with http:// or https://.")
        else:
            try:
                vid = store.save_human_view(
                    {
                        "kind": "relative" if short else "absolute",
                        "long": long,
                        "short": short,
                        "q": q / 100,
                        "horizon_months": int(months),
                        "confidence": conf / 100,
                        "p_hit": p_hit / 100,
                        "rationale": why.strip(),
                        "sources": [
                            {
                                "url": url.strip(),
                                "title": title.strip() or url.strip(),
                                "quote": quote.strip(),
                                "published_at": datetime.combine(day, time(0)).isoformat(),
                            }
                        ],
                    }
                )
                st.success(f"Saved as {vid}. Press Reload data to see it in the list.")
            except (ValueError, RuntimeError) as e:
                st.error(str(e))
