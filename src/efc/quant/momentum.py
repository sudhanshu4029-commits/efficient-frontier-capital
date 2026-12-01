"""12-1 momentum: compounded return over months t−12..t−2 (skips t−1 and t)."""

from datetime import date

import pandas as pd


def momentum_12_1(returns: pd.DataFrame, as_of: date) -> pd.Series:
    t = pd.Timestamp(as_of) + pd.offsets.MonthEnd(0)
    lo, hi = t - pd.offsets.MonthEnd(12), t - pd.offsets.MonthEnd(2)
    w = returns[(returns["month_end"] >= lo) & (returns["month_end"] <= hi)]
    g = w.groupby("symbol")["ret"]
    out = (1 + w["ret"]).groupby(w["symbol"]).prod() - 1
    return out[g.count() == 11].rename("mom_12_1")
