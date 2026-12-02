"""Daily prices behind a swappable source, and calendar-month simple returns."""

import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol

import pandas as pd

from efc.db import insert_df

RETRIES, RETRY_WAIT = 3, 5.0
COLS = ["date", "ticker", "open", "close", "adj_close", "volume"]


class PriceSource(Protocol):
    def daily(self, tickers: list[str], start: date, end: date) -> pd.DataFrame:
        """Long frame with COLS for start..end inclusive; `ticker` is the NSE symbol."""


def yahoo_history(ticker: str, start: date, end: date, actions: bool = False) -> pd.DataFrame:
    """Daily bars for start..end inclusive. Yahoo sometimes answers a good request with nothing
    (or a rate limit), so an empty reply is retried; empty after that means no data."""
    import yfinance as yf

    for attempt in range(RETRIES):
        if attempt:
            time.sleep(RETRY_WAIT * attempt)
        try:
            # Yahoo's `end` is exclusive.
            h = yf.Ticker(ticker).history(start=start, end=end + timedelta(days=1),
                                          auto_adjust=False, actions=actions)
        except Exception:
            continue
        if not h.empty:
            return h
    return pd.DataFrame()


class YFinanceSource:
    """Free default. A paid vendor can replace it behind the same protocol."""

    def __init__(self, raw_dir: Path | None = None):
        self.raw_dir = raw_dir

    def daily(self, tickers, start, end):
        from efc.data.universe import to_yf

        frames = []
        got = {s: yahoo_history(to_yf(s), start, end, actions=True) for s in tickers}
        for sym, h in got.items():
            if h.empty:
                continue
            h = h.reset_index()
            frames.append(pd.DataFrame({
                "date": pd.to_datetime(h["Date"]).dt.tz_localize(None).dt.normalize(),
                "ticker": sym, "open": h["Open"], "close": h["Close"],
                "adj_close": h["Adj Close"], "volume": h["Volume"],
                "dividend": h.get("Dividends", 0.0), "split": h.get("Stock Splits", 0.0)}))
        out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLS)
        if self.raw_dir is not None:
            d = self.raw_dir / "prices" / date.today().isoformat()
            d.mkdir(parents=True, exist_ok=True)
            out.to_parquet(d / f"prices_{start}_{end}.parquet", index=False)
        return out


def complete_rows(daily: pd.DataFrame) -> pd.DataFrame:
    """Drop rows without open/close/adj_close (e.g. a session pulled before the close)."""
    return daily.dropna(subset=["open", "close", "adj_close"])


def monthly_returns(daily: pd.DataFrame) -> pd.DataFrame:
    """Simple returns on adj_close, labelled with the calendar month-end date."""
    daily = complete_rows(daily)
    d = daily.drop_duplicates(["date", "ticker"]).sort_values(["ticker", "date"])
    d = d.assign(month_end=d["date"] + pd.offsets.MonthEnd(0))
    last = d.groupby(["ticker", "month_end"], as_index=False)["adj_close"].last()
    last["ret"] = last.groupby("ticker")["adj_close"].pct_change()
    out = last.dropna(subset=["ret"]).rename(columns={"ticker": "symbol"})
    return out[["month_end", "symbol", "ret"]].reset_index(drop=True)


def store_prices(con, daily: pd.DataFrame, downloaded_at: datetime | None = None) -> int:
    df = complete_rows(daily).drop_duplicates(["date", "ticker"]).assign(downloaded_at=downloaded_at
                                                          or datetime.now())
    df = df[["date", "ticker", "open", "close", "adj_close", "volume", "downloaded_at"]]
    insert_df(con, "insert or replace into prices_daily select date::DATE, ticker, open, close, "
              "adj_close, volume, downloaded_at from _df", df)
    return len(df)


def store_returns(con, rets: pd.DataFrame, as_of: datetime | None = None) -> int:
    df = rets.assign(as_of=as_of or datetime.now())
    insert_df(con, "insert or replace into returns_monthly select month_end::DATE, symbol, ret, "
              "as_of from _df", df)
    return len(df)


def store_actions(con, daily: pd.DataFrame, downloaded_at: datetime) -> int:
    """Dividends (per share) and splits (ratio, 0 = none) by ex-date; rebuilt on each refresh."""
    con.execute("delete from corporate_actions")
    if not {"dividend", "split"} <= set(daily.columns):
        return 0
    df = daily.drop_duplicates(["date", "ticker"]).fillna({"dividend": 0.0, "split": 0.0})
    df = df[(df["dividend"] > 0) | (df["split"] > 0)].assign(dl=downloaded_at)
    if len(df):
        insert_df(con, "insert into corporate_actions select date::DATE, ticker, dividend, split, "
                  "dl from _df", df)
    return len(df)
