"""Covariance estimators on monthly returns, annualised (×12)."""

import pandas as pd
from pypfopt.risk_models import CovarianceShrinkage


def sample_cov(rets: pd.DataFrame) -> pd.DataFrame:
    return rets.cov(ddof=1) * 12


def ledoit_wolf_cov(rets: pd.DataFrame) -> pd.DataFrame:
    """Ledoit–Wolf shrinkage (constant-variance target), the optimiser's default."""
    return CovarianceShrinkage(rets, returns_data=True, frequency=12).ledoit_wolf()


def lw_cov_unbalanced(rets: pd.DataFrame) -> pd.DataFrame:
    """Ledoit–Wolf for panels with gaps: demean each stock on its own months, then set missing
    months to 0 (its mean). Annualised ×12. Lets 36–59-month stocks in (docs/decisions.md)."""
    demeaned = (rets - rets.mean()).fillna(0.0)
    return ledoit_wolf_cov(demeaned)
