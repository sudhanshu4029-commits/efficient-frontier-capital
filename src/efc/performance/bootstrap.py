"""Stationary block bootstrap (Politis–Romano) confidence interval for the Sharpe ratio."""

import numpy as np
import pandas as pd


def _sharpe(ex: np.ndarray) -> float:
    return ex.mean() * 12 / (ex.std(ddof=1) * np.sqrt(12))


def stationary_indices(n: int, block: float, rng: np.random.Generator) -> np.ndarray:
    idx = np.empty(n, dtype=int)
    idx[0] = rng.integers(n)
    p = 1.0 / block
    for i in range(1, n):
        idx[i] = rng.integers(n) if rng.random() < p else (idx[i - 1] + 1) % n
    return idx


def sharpe_ci(r_p: pd.Series, rf: pd.Series, n_boot: int = 5000, block: int = 6,
              level: float = 0.90, seed: int = 0) -> tuple[float, float]:
    ex = np.asarray(r_p, dtype=float) - np.asarray(rf, dtype=float)
    rng = np.random.default_rng(seed)
    stats = [_sharpe(ex[stationary_indices(len(ex), block, rng)]) for _ in range(n_boot)]
    a = (1 - level) / 2
    return float(np.quantile(stats, a)), float(np.quantile(stats, 1 - a))
