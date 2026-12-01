"""Maximum-Sharpe (tangency) portfolio under v1 limits, by variable substitution."""

from dataclasses import dataclass

import cvxpy as cp
import numpy as np
import pandas as pd

from efc.portfolio.constraints import sector_matrix


@dataclass
class Portfolio:
    weights: pd.Series
    exp_ret: float
    sigma: float
    sharpe: float


def stats(w: pd.Series, mu: pd.Series, cov: pd.DataFrame, rf: float) -> Portfolio:
    r = float(w @ mu)
    s = float(np.sqrt(w @ cov.values @ w))
    return Portfolio(w, r, s, (r - rf) / s)


def tangency(mu: pd.Series, cov: pd.DataFrame, rf: float, sectors: pd.Series, limits) -> Portfolio:
    """min y'Σy  s.t. (μ−rf)'y = 1, y ≥ 0, y ≤ cap·κ, sector(y) ≤ cap_s·κ, κ = Σy; w = y/κ."""
    assets = mu.index
    y = cp.Variable(len(assets))
    k = cp.sum(y)
    S, _ = sector_matrix(assets, sectors)
    prob = cp.Problem(cp.Minimize(cp.quad_form(y, cp.psd_wrap(cov.loc[assets, assets].values))),
                      [(mu.values - rf) @ y == 1, y >= 0, y <= limits.max_stock * k,
                       S @ y <= limits.max_sector * k])
    prob.solve()
    if y.value is None:
        raise ValueError(f"tangency infeasible: {prob.status} (no asset beats rf?)")
    w = pd.Series(np.clip(y.value, 0, None), index=assets)
    return stats(w / w.sum(), mu, cov.loc[assets, assets], rf)
