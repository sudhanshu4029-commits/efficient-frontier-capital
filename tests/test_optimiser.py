import numpy as np
import pandas as pd
import pytest

from efc.config import get_settings
from efc.portfolio.optimiser import OptResult, optimise
from efc.portfolio.risk_models import ledoit_wolf_cov

rng = np.random.default_rng(5)
N = 60
SYMS = [f"S{i:02d}" for i in range(N)]
SECTORS = pd.Series([f"SEC{i % 8}" for i in range(N)], index=SYMS)
S = get_settings()
L = S.limits


@pytest.fixture(scope="module")
def case():
    f = rng.normal(0.01, 0.045, 72)
    betas = pd.Series(rng.uniform(0.6, 1.4, N), index=SYMS)
    rets = pd.DataFrame(np.outer(f, betas) + rng.normal(0.003, 0.06, (72, N)), columns=SYMS)
    cov = ledoit_wolf_cov(rets)
    cap = pd.Series(rng.lognormal(0, 1, N), index=SYMS)
    w_bench = cap / cap.sum()
    mu = pd.Series(0.065 + 2.5 * cov.values @ w_bench.values, index=SYMS) + rng.normal(0, 0.02, N)
    adv = pd.Series(5e8, index=SYMS)  # Rs 50 crore/day: liquidity not binding
    return mu, cov, betas, w_bench, adv


def _te(w, wb, cov):
    d = (w.reindex(cov.index).fillna(0) - wb.reindex(cov.index).fillna(0)).values
    return float(np.sqrt(d @ cov.values @ d))


def _check_all(r, mu, cov, betas, wb, adv, w_prev=None):
    w = r.weights
    assert w.sum() == pytest.approx(1, abs=1e-6)
    assert (w >= -1e-8).all() and (w <= L.max_stock + 1e-6).all()
    assert (w.groupby(SECTORS.reindex(w.index)).sum() <= L.max_sector + 1e-6).all()
    names = (w > 1e-6).sum()
    assert L.min_names <= names <= L.max_names
    assert L.beta_min - 1e-6 <= float(w @ betas.reindex(w.index)) <= L.beta_max + 1e-6
    assert _te(w, wb, cov) <= L.max_te + 1e-5
    assert (w * S.nav_inr <= L.max_adv_frac * adv.reindex(w.index) + 1).all()
    if w_prev is not None:
        allw = w.reindex(cov.index).fillna(0) - w_prev.reindex(cov.index).fillna(0)
        assert 0.5 * allw.abs().sum() <= L.max_turnover + 1e-6


def test_all_limits_hold(case):
    mu, cov, betas, wb, adv = case
    r = optimise(mu, cov, betas, SECTORS, wb, None, adv, S)
    assert isinstance(r, OptResult) and r.status == "optimal" and r.relaxations == []
    _check_all(r, mu, cov, betas, wb, adv)


def test_turnover_respected(case):
    mu, cov, betas, wb, adv = case
    first = optimise(mu, cov, betas, SECTORS, wb, None, adv, S)
    mu2 = mu + rng.normal(0, 0.05, N)
    r = optimise(mu2, cov, betas, SECTORS, wb, first.weights, adv, S)
    assert r.status == "optimal"
    _check_all(r, mu2, cov, betas, wb, adv, w_prev=first.weights)


def test_infeasible_beta_relaxes_in_order(case):
    mu, cov, _, wb, adv = case
    low = pd.Series(0.5, index=SYMS)
    r = optimise(mu, cov, low, SECTORS, wb, None, adv, S)
    assert r.status in ("relaxed", "held")
    if r.status == "relaxed":
        order = ["tracking_error", "beta_band", "turnover"]
        assert r.relaxations == order[:len(r.relaxations)] and "beta_band" in r.relaxations


def test_hopeless_holds_previous(case):
    mu, cov, betas, wb, _ = case
    tiny = pd.Series(1e5, index=SYMS)  # liquidity cap makes sum(w)=1 impossible
    prev = pd.Series(1 / 25, index=SYMS[:25])
    r = optimise(mu, cov, betas, SECTORS, wb, prev, tiny, S)
    assert r.status == "held"
    pd.testing.assert_series_equal(r.weights, prev)


def test_zero_adv_name_does_not_force_hold(case):
    mu, cov, betas, wb, adv = case
    adv2 = adv.copy()
    adv2.iloc[:36] = 0.0  # only 24 names are tradeable
    mu2 = mu.copy()
    mu2.iloc[:36] = mu.max() + 0.05  # the most attractive names are untradeable
    r = optimise(mu2, cov, betas, SECTORS, wb, None, adv2, S)
    assert r.status != "held"
    assert (r.weights.reindex(SYMS[:36]).fillna(0) == 0).all()
