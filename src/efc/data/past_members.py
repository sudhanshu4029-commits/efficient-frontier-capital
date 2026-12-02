"""Prices, share counts and sectors of companies that have left the Nifty 100. Backtests only.

Fetched once by `efc data past-members` and merged at each refresh. Their prices stop 40 days before
the newest daily price, so they can never make a live session look incomplete. Companies that no
longer trade have no Yahoo history: what is missing is reported, and stays a survivorship bias."""

from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from efc.config import CONFIG_DIR
from efc.data.universe import SECTORS

CUT_DAYS = 40
NSE_LISTS = ("ind_nifty500list.csv", "ind_niftytotalmarket_list.csv")


def past_symbols(con) -> list[str]:
    return [
        r[0]
        for r in con.execute(
            "select distinct symbol from membership where symbol not in "
            "(select symbol from universe) order by 1"
        ).fetchall()
    ]


def merge_past(daily: pd.DataFrame, past: pd.DataFrame) -> pd.DataFrame:
    cut = daily["date"].max() - pd.Timedelta(days=CUT_DAYS)
    p = past[~past["ticker"].isin(daily["ticker"].unique()) & (past["date"] <= cut)]
    return pd.concat([daily, p], ignore_index=True)


def _sectors(names: list[str]) -> dict[str, str]:
    """From NSE's wider index lists, then config/past_sectors.csv for names in none of them."""
    import httpx

    out: dict[str, str] = {}
    for f in NSE_LISTS:
        r = httpx.get(
            f"https://niftyindices.com/IndexConstituent/{f}",
            timeout=60,
            headers={"User-Agent": "Mozilla/5.0"},
            follow_redirects=True,
        )
        if r.status_code == 200:
            from io import BytesIO

            d = pd.read_csv(BytesIO(r.content))
            d["sector"] = d["Industry"].str.strip().map(SECTORS).fillna(d["Industry"])
            out |= {
                s: x
                for s, x in zip(d["Symbol"].str.strip(), d["sector"], strict=True)
                if s not in out
            }
    own = CONFIG_DIR / "past_sectors.csv"
    if own.exists():
        out |= dict(pd.read_csv(own)[["symbol", "sector"]].values)
    return {s: out[s] for s in names if s in out}


def download_past(con, raw_dir: Path, start: date) -> dict[str, list[str]]:
    """Fetch everything for past members. Returns the names with no prices, shares or sector."""
    import yfinance as yf

    from efc.data.prices import COLS, yahoo_history
    from efc.data.universe import to_yf

    names = past_symbols(con)
    sector = _sectors(names)
    frames, rows = [], []
    for s in names:
        h = yahoo_history(to_yf(s), start, date.today() - timedelta(days=1), actions=True)
        shares = None
        if not h.empty:
            h = h.reset_index()
            frames.append(
                pd.DataFrame(
                    {
                        "date": pd.to_datetime(h["Date"]).dt.tz_localize(None).dt.normalize(),
                        "ticker": s,
                        "open": h["Open"],
                        "close": h["Close"],
                        "adj_close": h["Adj Close"],
                        "volume": h["Volume"],
                        "dividend": h.get("Dividends", 0.0),
                        "split": h.get("Stock Splits", 0.0),
                    }
                )
            )
            try:
                shares = yf.Ticker(to_yf(s)).info.get("sharesOutstanding")
            except Exception:
                shares = None
        rows.append({"symbol": s, "sector": sector.get(s), "shares": shares})
    out = raw_dir / "past_members" / date.today().isoformat()
    out.mkdir(parents=True, exist_ok=True)
    prices = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLS)
    prices.to_parquet(out / "prices.parquet", index=False)
    info = pd.DataFrame(rows)
    info.to_csv(out / "names.csv", index=False)
    have = set(prices["ticker"])
    return {
        "no_prices": [s for s in names if s not in have],
        "no_shares": info[info["shares"].isna() & info["symbol"].isin(have)]["symbol"].tolist(),
        "no_sector": info[info["sector"].isna() & info["symbol"].isin(have)]["symbol"].tolist(),
    }
