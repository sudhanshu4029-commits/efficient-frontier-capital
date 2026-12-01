"""Benchmark: Nifty 100 TRI (niftyindices.com CSV). Proxy fallback: ^CNX100 price index."""

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from efc.db import insert_df

PROXY_TICKER = "^CNX100"


def parse_tri_csv(path: Path) -> pd.DataFrame:
    """niftyindices export → [date, level]. Accepts 'Total Returns Index'-like or Close columns."""
    raw = pd.read_csv(path)
    raw.columns = [c.strip() for c in raw.columns]
    col = next((c for c in raw.columns if "total" in c.lower() or c.upper() == "TRI"), None)
    col = col or next(c for c in raw.columns if c.lower() in ("close", "adj_close", "level"))
    dcol = next(c for c in raw.columns if c.lower() == "date")
    out = pd.DataFrame({"date": pd.to_datetime(raw[dcol], format="mixed", dayfirst=True),
                        "level": pd.to_numeric(raw[col], errors="coerce")})
    return out.dropna().sort_values("date").drop_duplicates("date", keep="last")


def monthly_benchmark(daily: pd.DataFrame) -> pd.DataFrame:
    d = daily.assign(month_end=daily["date"] + pd.offsets.MonthEnd(0))
    m = d.groupby("month_end", as_index=False)["level"].last().rename(columns={"level": "tri"})
    m["ret"] = m["tri"].pct_change()
    return m.dropna(subset=["ret"]).reset_index(drop=True)


def store_benchmark(con, monthly: pd.DataFrame, source: str, downloaded_at: datetime) -> None:
    con.execute("delete from benchmark")
    insert_df(con, "insert into benchmark select month_end::DATE, tri, ret, src, dl from _df",
              monthly.assign(src=source, dl=downloaded_at))


def download_proxy(raw_dir: Path, day: str) -> Path:
    import yfinance as yf

    h = yf.Ticker(PROXY_TICKER).history(start="2006-01-01", auto_adjust=False).reset_index()
    out = raw_dir / "benchmark" / day / "cnx100_price_proxy.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"Date": pd.to_datetime(h["Date"]).dt.strftime("%Y-%m-%d"),
                  "Close": h["Close"]}).to_csv(out, index=False)
    return out


def panel_vs_benchmark(con) -> float:
    """Max |cap-weighted panel return − benchmark return| over common months (sanity check).
    Weights = shares × previous month-end adj_close."""
    px = con.execute("select date, symbol, adj_close from prices_daily").df()
    sh = con.execute("select symbol, last(shares order by as_of) shares from shares_outstanding "
                     "group by symbol").df().set_index("symbol")["shares"]
    if px.empty or sh.empty:
        return float("nan")
    px["month_end"] = px["date"] + pd.offsets.MonthEnd(0)
    lvl = px.sort_values("date").groupby(["month_end", "symbol"])["adj_close"].last().unstack()
    cap = (lvl * sh.reindex(lvl.columns)).shift(1)
    ret = lvl.pct_change()
    panel = ((cap / cap.sum(axis=1).to_numpy()[:, None]) * ret).sum(axis=1, min_count=1).dropna()
    b = con.execute("select month_end, ret from benchmark").df()
    b = b.set_index(pd.to_datetime(b["month_end"]))["ret"]
    both = pd.concat([panel.rename("p"), b.rename("b")], axis=1, join="inner")
    return float(np.max(np.abs(both["p"] - both["b"])))
