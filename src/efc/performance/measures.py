"""Performance measures on monthly returns (annualised ×12, σ ×√12). Always after costs."""

import numpy as np
import pandas as pd
import statsmodels.api as sm


def max_drawdown(r: pd.Series) -> float:
    nav = np.cumprod(1 + np.asarray(r, dtype=float))
    peak = np.maximum.accumulate(np.r_[1.0, nav])[1:]
    return float((nav / peak - 1).min())


def measures(r_p: pd.Series, r_m: pd.Series, rf: pd.Series,
             turnover: pd.Series | None = None) -> dict:
    rp, rm, f = (np.asarray(x, dtype=float) for x in (r_p, r_m, rf))
    ex, exm, act = rp - f, rm - f, rp - rm
    sd_ex = ex.std(ddof=1)
    sharpe = ex.mean() * 12 / (sd_ex * np.sqrt(12))
    down = np.sqrt(np.mean(np.minimum(ex, 0) ** 2))
    fit = sm.OLS(ex, sm.add_constant(exm)).fit()
    alpha, beta = float(fit.params[0]), float(fit.params[1])
    te = act.std(ddof=1) * np.sqrt(12)
    out = {
        "ann_return": rp.mean() * 12,
        "ann_vol": rp.std(ddof=1) * np.sqrt(12),
        "sharpe": sharpe,
        "sortino": ex.mean() * 12 / (down * np.sqrt(12)) if down > 0 else np.nan,
        "beta": beta,
        "treynor": ex.mean() * 12 / beta,
        "jensen_alpha": alpha * 12,
        "t_alpha": float(fit.tvalues[0]),
        "m2": f.mean() * 12 + sharpe * exm.std(ddof=1) * np.sqrt(12),
        "tracking_error": te,
        "info_ratio": act.mean() * 12 / te if te > 0 else np.nan,
        "max_drawdown": max_drawdown(rp),
        "n_months": len(rp),
    }
    if turnover is not None:
        out["avg_monthly_turnover"] = float(np.mean(turnover))
    return {k: float(v) for k, v in out.items()}
