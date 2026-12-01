"""Black–Litterman by hand (numpy). PyPortfolioOpt is used only in tests to check it."""

from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd


@dataclass
class ViewSpec:
    kind: Literal["absolute", "relative"]
    long: list[str]
    short: list[str] = field(default_factory=list)
    q: float = 0.0
    confidence: float = 0.5  # Idzorek confidence in (0, 1]


def views_to_pq(views: list[ViewSpec], assets) -> tuple[np.ndarray, np.ndarray]:
    idx = {a: i for i, a in enumerate(assets)}
    P = np.zeros((len(views), len(idx)))
    for k, v in enumerate(views):
        for a in v.long:
            P[k, idx[a]] = 1.0 / len(v.long)
        if v.kind == "relative":
            for a in v.short:
                P[k, idx[a]] = -1.0 / len(v.short)
    return P, np.array([v.q for v in views], dtype=float)


def idzorek_omega(views: list[ViewSpec], cov: pd.DataFrame, pi: pd.Series,
                  tau: float) -> np.ndarray:
    """Diagonal Ω with ω_k = τ·α_k·p_kΣp_k', α_k = (1−c_k)/c_k (closed form of Idzorek)."""
    P, _ = views_to_pq(views, cov.index)
    S = cov.values
    om = [tau * ((1 - v.confidence) / v.confidence) * float(P[k] @ S @ P[k])
          for k, v in enumerate(views)]
    return np.diag(om)


def bl_posterior(pi: pd.Series, cov: pd.DataFrame, P: np.ndarray, Q: np.ndarray,
                 omega: np.ndarray, tau: float = 0.05) -> pd.Series:
    """μ_BL = Π + τΣP'(PτΣP' + Ω)⁻¹(Q − PΠ). With no views, returns Π."""
    if P.size == 0:
        return pi.copy()
    ts = tau * cov.values
    middle = P @ ts @ P.T + omega
    adj = ts @ P.T @ np.linalg.solve(middle, Q - P @ pi.values)
    return pd.Series(pi.values + adj, index=pi.index, name="mu_bl")
