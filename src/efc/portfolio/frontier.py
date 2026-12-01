"""Constrained mean-variance frontier (long-only, stock and sector caps)."""

import cvxpy as cp
import numpy as np
import pandas as pd

from efc.portfolio.constraints import basic


def _solve(mu, cov, sectors, limits, target=None, maximise_return=False):
    w = cp.Variable(len(mu))
    cons = basic(w, mu.index, sectors, limits)
    if target is not None:
        cons.append(mu.values @ w >= target)
    obj = (cp.Maximize(mu.values @ w) if maximise_return
           else cp.Minimize(cp.quad_form(w, cp.psd_wrap(cov.values))))
    cp.Problem(obj, cons).solve()
    return None if w.value is None else pd.Series(np.clip(w.value, 0, None), index=mu.index)


def frontier(mu: pd.Series, cov: pd.DataFrame, sectors: pd.Series, limits,
             n_points: int = 25) -> pd.DataFrame:
    cov = cov.loc[mu.index, mu.index]
    w_min = _solve(mu, cov, sectors, limits)
    w_max = _solve(mu, cov, sectors, limits, maximise_return=True)
    lo, hi = float(w_min @ mu), float(w_max @ mu)
    rows = []
    for tgt in np.linspace(lo, hi, n_points):
        w = _solve(mu, cov, sectors, limits, target=tgt - 1e-9)
        if w is None:
            continue
        w = w / w.sum()
        rows.append({"target": float(w @ mu), "sigma": float(np.sqrt(w @ cov.values @ w)),
                     "weights": w})
    return pd.DataFrame(rows).sort_values("sigma").reset_index(drop=True)
