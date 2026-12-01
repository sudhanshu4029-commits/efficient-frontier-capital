"""Factsheet v1: NAV chart and measures table, as a self-contained HTML file."""

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from efc import DISCLAIMER
from efc.config import get_settings
from efc.performance.bootstrap import sharpe_ci
from efc.performance.measures import measures


def factsheet(con, book: str, as_of: date, navs: pd.DataFrame | None = None, bench: str = "A",
              rf=None, out_dir: Path | None = None, note: str = "") -> Path:
    """navs: [month_end, <book>, <bench>] NAV levels (after costs). rf: monthly r_f aligned to
    the returns (len(navs) entries; the first is ignored), else read from the rf table."""
    s = get_settings()
    out_dir = out_dir or s.path(s.reports_dir)
    navs = navs[navs["month_end"] <= pd.Timestamp(as_of)].reset_index(drop=True)
    r_p = navs[book].pct_change().fillna(navs[book].iloc[0] - 1)
    r_m = navs[bench].pct_change().fillna(navs[bench].iloc[0] - 1)
    if rf is None:
        f = con.execute("select month_end, rf_monthly from rf").df()
        rf = (pd.Series(f["rf_monthly"].values, index=pd.to_datetime(f["month_end"]))
              .reindex(pd.to_datetime(navs["month_end"])).ffill().values)
    rf = np.asarray(rf, dtype=float)[: len(navs)]
    m = measures(r_p, r_m, rf)
    lo, hi = sharpe_ci(r_p, rf, n_boot=2000)
    fig = go.Figure()
    for col in (book, bench):
        fig.add_trace(go.Scatter(x=navs["month_end"], y=navs[col], name=col))
    fig.update_layout(title=f"{book} vs {bench}: NAV after costs", height=420)
    rows = "".join(f"<tr><td>{k}</td><td>{v:.4f}</td></tr>" for k, v in m.items())
    html = f"""<!doctype html><html><head><meta charset="utf-8">
<title>Factsheet {book} {as_of:%b %Y}</title></head><body style="font-family:sans-serif">
<p><b>{DISCLAIMER}</b></p><h1>Efficient Frontier Capital: book {book}</h1>
<p>Monthly returns after costs, to {as_of}. {note}</p>
{fig.to_html(full_html=False, include_plotlyjs="cdn")}
<table border="1" cellpadding="4">{rows}
<tr><td>sharpe 90% CI (stationary bootstrap, block 6)</td><td>[{lo:.3f}, {hi:.3f}]</td></tr>
</table><footer><p>{DISCLAIMER}</p></footer></body></html>"""
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"factsheet_{book}_{as_of:%Y%m}.html"
    p.write_text(html, encoding="utf-8")
    return p
