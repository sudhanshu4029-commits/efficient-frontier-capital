"""Front page: what this fund is and where it stands today."""

import pandas as pd
import streamlit as st

from efc.config import get_settings
from efc.interfaces import queries, showcase, ui
from efc.live.calendar import now_ist

con = ui.page(
    "Efficient Frontier Capital",
    "A paper-traded Nifty 100 fund, run like a real one. **People and AI propose, the math sizes, "
    "risk can veto.** It measures, after costs, whether human and AI views add anything to theory.",
)

start = get_settings().live_start
books = queries.live_books(con)
data_to = queries.last_date(con)
cols = st.columns(4)
if books:
    first = con.execute("select min(date) from nav").fetchall()[0][0]
    cols[0].metric("First fill", f"{first:%d %b}")
else:
    days = (start.date() - now_ist().date()).days
    cols[0].metric(f"Goes live in {days} days" if days > 0 else "Live since", f"{start:%d %b}")
cols[1].metric("Prices to", f"{data_to:%d %b}" if data_to else "none")
read = con.execute("select count(*) from events").fetchall()[0][0]
cols[2].metric("Filings labelled", f"{read:,}")
n = con.execute("select count(*) from views where status = 'active'").fetchall()[0][0]
cols[3].metric("Views on file", f"{n:,}")

st.subheader("The books")
last = queries.committee(con)
latest = last.drop_duplicates("book").set_index("book") if len(last) else None
rows, none = [], "not shown yet" if showcase.enabled() else "none yet"
for b, name in queries.BOOK_NAMES.items():
    if b == "A":
        continue
    seen = latest is not None and b in latest.index
    rows.append(
        {
            "Book": b,
            "What drives it": name,
            "Last decision": str(latest.loc[b, "date"]) if seen else none,
            "Outcome": latest.loc[b, "outcome"] if seen else "",
        }
    )
ui.table(pd.DataFrame(rows))

st.subheader("How a decision is made")
st.markdown(
    "1. AI desks read exchange filings. Every fact needs a quote found in the filing.\n"
    "2. Analysts, human or AI, propose a view with a size, a confidence and a source.\n"
    "3. A devil's advocate argues against each AI view, which can cut its confidence.\n"
    "4. Black–Litterman blends the views with equilibrium returns, and an optimiser sets the "
    "weights.\n"
    "5. Risk limits and compliance can veto the result. Nobody can override them.\n"
    "6. The paper broker fills at the next open, after costs. A hash of each decision is published."
)
