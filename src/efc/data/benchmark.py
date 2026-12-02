"""Benchmark: Nifty 100 TRI (niftyindices.com CSV). Proxy fallback: ^CNX100 price index."""

from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from efc.data.prices import yahoo_history
from efc.db import insert_df

PROXY_TICKER = "^CNX100"


def parse_tri_csv(path: Path) -> pd.DataFrame:
    """niftyindices export → [date, level]. Accepts 'Total Returns Index'-like or Close columns."""
    raw = pd.read_csv(path)
    raw.columns = [c.strip() for c in raw.columns]
    col = next((c for c in raw.columns if "total" in c.lower() or c.upper() == "TRI"), None)
    col = col or next(c for c in raw.columns if c.lower() in ("close", "adj_close", "level"))
    dcol = next(c for c in raw.columns if c.lower() == "date")
    text = raw[dcol].astype(str).str.strip()
    iso = text.str.match(r"\d{4}-").all()  # dayfirst would read 2026-11-12 as 11 December
    dates = pd.to_datetime(text) if iso else pd.to_datetime(text, format="mixed", dayfirst=True)
    out = pd.DataFrame({"date": dates,
                        "level": pd.to_numeric(raw[col], errors="coerce")})
    return out.dropna().sort_values("date").drop_duplicates("date", keep="last")


def monthly_benchmark(daily: pd.DataFrame) -> pd.DataFrame:
    d = daily.assign(month_end=daily["date"] + pd.offsets.MonthEnd(0))
    m = d.groupby("month_end", as_index=False)["level"].last().rename(columns={"level": "tri"})
    m["ret"] = m["tri"].pct_change()
    return m.dropna(subset=["ret"]).reset_index(drop=True)


def splice(tri: pd.DataFrame, proxy: pd.DataFrame) -> pd.DataFrame:
    """TRI levels, extended past their last date with the proxy's daily returns."""
    last = tri["date"].max()
    tail = proxy[proxy["date"] >= last]
    if len(tail) < 2 or tail["date"].iloc[0] != last:
        return tri
    ext = tail.iloc[1:].assign(level=tail["level"].iloc[1:] / tail["level"].iloc[0]
                               * tri["level"].iloc[-1])
    return pd.concat([tri, ext], ignore_index=True)


def store_benchmark_daily(con, daily: pd.DataFrame, source: str, downloaded_at: datetime) -> None:
    con.execute("delete from benchmark_daily")
    insert_df(con, "insert into benchmark_daily select date::DATE, level, src, dl from _df",
              daily.assign(src=source, dl=downloaded_at))


def store_benchmark(con, monthly: pd.DataFrame, source: str, downloaded_at: datetime) -> None:
    con.execute("delete from benchmark")
    insert_df(con, "insert into benchmark select month_end::DATE, tri, ret, src, dl from _df",
              monthly.assign(src=source, dl=downloaded_at))


def download_proxy(raw_dir: Path, day: str, through: date) -> Path:
    h = yahoo_history(PROXY_TICKER, date(2006, 1, 1), through).reset_index()
    h = h.dropna(subset=["Close"]) if "Close" in h else h
    if h.empty:
        raise RuntimeError("benchmark proxy download is empty")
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
