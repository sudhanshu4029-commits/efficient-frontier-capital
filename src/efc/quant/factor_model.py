"""Carhart four-factor regression (IIMA factors), HAC errors."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import statsmodels.api as sm

COLS = ["mkt_rf", "smb", "hml", "wml"]


@dataclass
class FFResult:
    alpha: float
    b_mkt: float
    s_smb: float
    h_hml: float
    w_wml: float
    t_alpha: float
    t_mkt: float
    t_smb: float
    t_hml: float
    t_wml: float
    r2: float
    n: int


def four_factor(excess_i: pd.Series, factors: pd.DataFrame) -> FFResult:
    x = sm.add_constant(np.asarray(factors[COLS], dtype=float))
    fit = sm.OLS(np.asarray(excess_i, dtype=float), x).fit(cov_type="HAC",
                                                           cov_kwds={"maxlags": 3})
    p, t = fit.params, fit.tvalues
    return FFResult(*map(float, p), *map(float, t), r2=float(fit.rsquared), n=int(fit.nobs))
