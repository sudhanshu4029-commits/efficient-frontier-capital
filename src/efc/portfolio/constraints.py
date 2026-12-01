"""Shared long-only, stock-cap and sector-cap constraints for cvxpy problems."""

import cvxpy as cp
import numpy as np
import pandas as pd


def sector_matrix(assets: pd.Index, sectors: pd.Series) -> tuple[np.ndarray, list[str]]:
    names = sorted(sectors.reindex(assets).fillna("UNKNOWN").unique())
    s = sectors.reindex(assets).fillna("UNKNOWN")
    return np.array([(s == n).to_numpy(dtype=float) for n in names]), names


def basic(w: cp.Variable, assets: pd.Index, sectors: pd.Series, limits, scale=1.0) -> list:
    """sum(w)=scale, 0<=w<=max_stock*scale, sector sums <= max_sector*scale."""
    S, _ = sector_matrix(assets, sectors)
    return [cp.sum(w) == scale, w >= 0, w <= limits.max_stock * scale,
            S @ w <= limits.max_sector * scale]
