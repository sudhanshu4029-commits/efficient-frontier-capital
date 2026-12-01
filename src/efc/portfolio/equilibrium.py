"""Reverse optimisation: implied risk aversion λ and equilibrium returns Π = λΣw_mkt."""

import pandas as pd


def implied_lambda(mkt_excess_rets: pd.Series) -> float:
    """λ = E[r_m − rf] / Var(r_m − rf); monthly inputs, annualising cancels (12m / 12v)."""
    return float(mkt_excess_rets.mean() / mkt_excess_rets.var(ddof=1))


def implied_returns(cov: pd.DataFrame, w_mkt: pd.Series, lam: float) -> pd.Series:
    w = w_mkt.reindex(cov.index).fillna(0.0)
    return (lam * cov @ w).rename("pi")
