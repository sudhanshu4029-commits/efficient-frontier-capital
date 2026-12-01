"""Covariance estimators on monthly returns, annualised (×12)."""

import pandas as pd
from pypfopt.risk_models import CovarianceShrinkage


def sample_cov(rets: pd.DataFrame) -> pd.DataFrame:
    return rets.cov(ddof=1) * 12


def ledoit_wolf_cov(rets: pd.DataFrame) -> pd.DataFrame:
    """Ledoit–Wolf shrinkage (constant-variance target), the optimiser's default."""
    return CovarianceShrinkage(rets, returns_data=True, frequency=12).ledoit_wolf()
