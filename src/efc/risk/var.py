"""Value at risk over one month, as a positive loss. A report, never an input to B's weights."""

import numpy as np
import pandas as pd
from scipy.stats import norm


def portfolio_returns(weights: pd.Series, rets: pd.DataFrame) -> pd.Series:
    """Returns of today's weights in each past month. A name with no return that month is left out
    and the rest are scaled up."""
    r = rets.reindex(columns=weights.index)
    have = r.notna() * weights
    total = have.sum(axis=1)
    return ((r.fillna(0.0) * have).sum(axis=1) / total)[total > 0]


def hist_var(weights: pd.Series, monthly_rets: pd.DataFrame, level: float = 0.95) -> float:
    return float(-np.percentile(portfolio_returns(weights, monthly_rets), 100 * (1 - level)))


def param_var(weights: pd.Series, cov: pd.DataFrame, mu: pd.Series, level: float = 0.95) -> float:
    """cov and mu must cover the same period as the answer (monthly in, monthly out)."""
    a = weights.index
    w = weights.to_numpy()
    sd = float(np.sqrt(w @ cov.loc[a, a].to_numpy() @ w))
    return float(norm.ppf(level) * sd - w @ mu.reindex(a).to_numpy())
