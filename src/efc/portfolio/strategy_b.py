"""Strategy B (theory only): Black–Litterman with no views (μ = Π) → constrained optimiser.
Every input is read as of the decision date. Shared by the backtest and the live job."""

from dataclasses import dataclass
from datetime import date

import pandas as pd

from efc.data.membership import members_on
from efc.portfolio.equilibrium import implied_lambda, implied_returns
from efc.portfolio.market_weights import market_weights
from efc.portfolio.optimiser import OptResult, optimise
from efc.portfolio.risk_models import lw_cov_unbalanced
from efc.quant.scl import excess_panel, run_scl
from efc.risk import compliance

LAMBDA_FLOOR = 1.0


@dataclass
class BInputs:
    mu: pd.Series
    cov: pd.DataFrame
    betas: pd.Series
    sectors: pd.Series
    w_mkt: pd.Series
    adv: pd.Series
    lam: float


def adv_inr(con, as_of: date, days: int = 20) -> pd.Series:
    # Averaged here, not in SQL: a parallel sum adds in a different order each run, which is enough
    # to move the optimiser's last digits and make a decision impossible to reproduce exactly.
    df = con.execute("""select symbol, close * volume v from (
        select symbol, date, close, volume,
               row_number() over (partition by symbol order by date desc) rn
        from prices_daily where date <= ?) where rn <= ? order by symbol, date""",
        [as_of, days]).df()
    return df.groupby("symbol")["v"].mean().rename("adv")


def b_inputs(con, as_of: date, settings) -> BInputs | None:
    sc = run_scl(con, as_of, settings.window_months, settings.min_obs_months)
    members = set(members_on(as_of, con))
    wide, mkt = excess_panel(con, as_of, settings.window_months)
    syms = [s for s in sc.index if s in members]
    w_mkt = market_weights(con, as_of).reindex(syms).dropna()
    syms = list(w_mkt.index)
    if len(syms) < settings.limits.min_names:
        return None
    cov = lw_cov_unbalanced(wide[syms])
    w_mkt = w_mkt / w_mkt.sum()
    lam = max(implied_lambda(mkt), LAMBDA_FLOOR)
    sectors = pd.Series(dict(con.execute("select symbol, sector from universe").fetchall()))
    adv = adv_inr(con, as_of).reindex(syms).fillna(0.0)
    # A restricted name can't be bought, so it leaves the book instead of vetoing it every week.
    adv[adv.index.isin(compliance.restricted())] = 0.0
    return BInputs(implied_returns(cov, w_mkt, lam), cov, sc["beta"].reindex(syms),
                   sectors, w_mkt, adv, lam)


def b_target(con, as_of: date, w_prev: pd.Series | None, settings) -> tuple[OptResult, BInputs]:
    x = b_inputs(con, as_of, settings)
    if x is None:
        held = w_prev if w_prev is not None else pd.Series(dtype=float)
        return OptResult(held, "held", ["insufficient_universe"]), None
    r = optimise(x.mu, x.cov, x.betas, x.sectors, x.w_mkt, w_prev, x.adv, settings, lam=x.lam)
    return r, x
