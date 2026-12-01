"""Security characteristic line: excess stock return on excess market return, HAC errors."""

from dataclasses import asdict, dataclass
from datetime import date

import numpy as np
import pandas as pd
import statsmodels.api as sm


@dataclass
class SCLResult:
    alpha: float
    beta: float
    r2: float
    t_alpha: float
    t_beta: float
    resid_sd: float
    n: int


def scl(excess_i: pd.Series, excess_m: pd.Series) -> SCLResult:
    y = np.asarray(excess_i, dtype=float)
    x = sm.add_constant(np.asarray(excess_m, dtype=float))
    fit = sm.OLS(y, x).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
    return SCLResult(alpha=float(fit.params[0]), beta=float(fit.params[1]), r2=float(fit.rsquared),
                     t_alpha=float(fit.tvalues[0]), t_beta=float(fit.tvalues[1]),
                     resid_sd=float(np.sqrt(fit.mse_resid)), n=int(fit.nobs))


def excess_panel(con, as_of: date, window: int) -> tuple[pd.DataFrame, pd.Series]:
    """Wide excess returns (months × symbols) and excess market, last `window` months ≤ as_of.
    Unreviewed data_flags rows are removed (set to NaN), never filled."""
    months = [r[0] for r in con.execute(
        "select b.month_end from benchmark b join rf using (month_end) where b.month_end <= ? "
        "order by 1 desc limit ?", [as_of, window]).fetchall()]
    if not months:
        return pd.DataFrame(), pd.Series(dtype=float)
    lo = min(months)
    r = con.execute("""
        select r.month_end, r.symbol, r.ret - f.rf_monthly ex from returns_monthly r
        join rf f using (month_end)
        where r.month_end between ? and ?
          and not exists (select 1 from data_flags d where d.symbol = r.symbol
                          and d.month_end = r.month_end and not d.reviewed)
    """, [lo, as_of]).df()
    m = con.execute("select b.month_end, b.ret - f.rf_monthly ex from benchmark b "
                    "join rf f using (month_end) where b.month_end between ? and ?",
                    [lo, as_of]).df()
    wide = r.pivot(index="month_end", columns="symbol", values="ex").sort_index()
    mkt = m.set_index("month_end")["ex"].sort_index()
    return wide.reindex(mkt.index), mkt


def run_scl(con, as_of: date, window: int = 60, min_obs: int = 36) -> pd.DataFrame:
    wide, mkt = excess_panel(con, as_of, window)
    rows = {}
    for sym in wide.columns:
        s = wide[sym].dropna()
        if len(s) < min_obs:
            continue  # short history: excluded, not filled
        rows[sym] = asdict(scl(s, mkt.loc[s.index]))
    return pd.DataFrame.from_dict(rows, orient="index").sort_index()
