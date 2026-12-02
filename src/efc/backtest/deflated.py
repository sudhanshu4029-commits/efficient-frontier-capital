"""Deflated Sharpe ratio (Bailey & López de Prado, 2014): the probability that the true Sharpe ratio
is above what the best of `n_trials` worthless strategies would show by luck."""

import numpy as np
from scipy.stats import norm


def deflated_sharpe(
    sr: float, n_trials: int, skew: float, kurt: float, T: int, var_trials: float | None = None
) -> float:
    """`sr` is per period, not annual; `kurt` is 3 for a normal. `var_trials` is the variance of the
    trials' Sharpe ratios; by default the sampling variance of a worthless strategy's, 1/(T-1)."""
    v = 1 / (T - 1) if var_trials is None else var_trials
    luck = 0.0
    if n_trials > 1:
        g = np.euler_gamma
        z1, z2 = norm.ppf(1 - 1 / n_trials), norm.ppf(1 - 1 / (n_trials * np.e))
        luck = np.sqrt(v) * ((1 - g) * z1 + g * z2)
    spread = np.sqrt(1 - skew * sr + (kurt - 1) / 4 * sr**2)
    return float(norm.cdf((sr - luck) * np.sqrt(T - 1) / spread))
