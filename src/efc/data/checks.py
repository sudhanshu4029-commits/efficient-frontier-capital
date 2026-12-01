"""Data checks: suspicious returns (likely unadjusted split/bonus) are flagged and masked."""

from datetime import datetime

import pandas as pd


def flag_outliers(returns: pd.DataFrame, threshold: float = 0.50) -> pd.DataFrame:
    f = returns[returns["ret"].abs() > threshold]
    return pd.DataFrame({"month_end": f["month_end"], "symbol": f["symbol"],
                         "kind": "abs_ret_gt_50pct", "value": f["ret"]}).reset_index(drop=True)


def flag_daily_jumps(daily: pd.DataFrame, threshold: float = 0.35) -> pd.DataFrame:
    """One-day |adj_close move| > threshold: the signature of an unadjusted split or bonus
    (a 1:1 bonus halves the price overnight even when the month's return looks normal)."""
    d = daily.dropna(subset=["adj_close"]).sort_values(["ticker", "date"])
    jump = d.groupby("ticker")["adj_close"].pct_change()
    hit = d[jump.abs() > threshold].assign(value=jump[jump.abs() > threshold])
    kind = f"daily_jump_gt_{round(threshold * 100)}pct"
    out = pd.DataFrame({"month_end": hit["date"] + pd.offsets.MonthEnd(0),
                        "symbol": hit["ticker"], "kind": kind, "value": hit["value"]})
    return out.drop_duplicates(["month_end", "symbol"]).reset_index(drop=True)


def estimation_mask(returns: pd.DataFrame, flags: pd.DataFrame) -> pd.Series:
    """True where a (month_end, symbol) row may be used for estimation."""
    bad = set(zip(pd.to_datetime(flags["month_end"]), flags["symbol"], strict=True))
    keys = zip(pd.to_datetime(returns["month_end"]), returns["symbol"], strict=True)
    return pd.Series([k not in bad for k in keys], index=returns.index)


def store_flags(con, flags: pd.DataFrame) -> int:
    """Insert new flags only; existing rows (and their `reviewed` state) are kept."""
    n = 0
    for r in flags.itertuples():
        exists = con.execute("select 1 from data_flags where month_end = ? and symbol = ? and "
                             "kind = ?", [r.month_end.date(), r.symbol, r.kind]).fetchone()
        if not exists:
            con.execute("insert into data_flags values (?, ?, ?, ?, false, ?)",
                        [r.month_end.date(), r.symbol, r.kind, r.value, datetime.now()])
            n += 1
    return n


def unreviewed_flags(con) -> pd.DataFrame:
    return con.execute("select month_end, symbol, kind, value from data_flags "
                       "where not reviewed").df()
