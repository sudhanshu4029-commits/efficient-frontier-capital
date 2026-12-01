import numpy as np
import pandas as pd
import pytest
from pypfopt import EfficientFrontier

from efc.config import Limits
from efc.portfolio.cal import cal_allocations
from efc.portfolio.frontier import frontier
from efc.portfolio.risk_models import ledoit_wolf_cov, sample_cov
from efc.portfolio.tangency import Portfolio, tangency

rng = np.random.default_rng(3)
N, T = 30, 72
SYMS = [f"S{i:02d}" for i in range(N)]
SECTORS = pd.Series([f"SEC{i % 6}" for i in range(N)], index=SYMS)
LIM = Limits()
RF = 0.065


@pytest.fixture(scope="module")
def data():
    f = rng.normal(0.01, 0.045, T)
    betas = rng.uniform(0.6, 1.4, N)
    rets = pd.DataFrame(np.outer(f, betas) + rng.normal(0.004, 0.06, (T, N)), columns=SYMS)
    mu = pd.Series(rng.uniform(0.08, 0.20, N), index=SYMS)
    return rets, mu, ledoit_wolf_cov(rets)


def _check(w):
    assert w.sum() == pytest.approx(1, abs=1e-6)
    assert (w >= -1e-7).all() and (w <= LIM.max_stock + 1e-6).all()
    assert (w.groupby(SECTORS).sum() <= LIM.max_sector + 1e-6).all()


def test_sample_cov_annualised(data):
    rets, _, _ = data
    s = sample_cov(rets)
    assert s.iloc[0, 0] == pytest.approx(rets.iloc[:, 0].var(ddof=1) * 12)


def test_lw_better_conditioned(data):
    rets, _, lw = data
    assert np.linalg.cond(lw.values) < np.linalg.cond(sample_cov(rets).values)


def test_frontier_points_feasible(data):
    _, mu, cov = data
    fr = frontier(mu, cov, SECTORS, LIM, n_points=10)
    assert len(fr) >= 8
    for w in fr["weights"]:
        _check(w)
    assert fr["sigma"].is_monotonic_increasing


def test_tangency_dominates_frontier(data):
    _, mu, cov = data
    t = tangency(mu, cov, RF, SECTORS, LIM)
    assert isinstance(t, Portfolio)
    _check(t.weights)
    fr = frontier(mu, cov, SECTORS, LIM, n_points=15)
    assert all(t.sharpe >= (tgt - RF) / s - 1e-6 for tgt, s in zip(fr["target"], fr["sigma"]))


def test_tangency_matches_pypfopt(data):
    _, mu, cov = data
    t = tangency(mu, cov, RF, SECTORS, LIM)
    ef = EfficientFrontier(mu, cov, weight_bounds=(0, LIM.max_stock))
    ef.add_sector_constraints(SECTORS.to_dict(), {s: 0 for s in SECTORS.unique()},
                              {s: LIM.max_sector for s in SECTORS.unique()})
    ref = pd.Series(ef.max_sharpe(risk_free_rate=RF))
    assert np.abs(t.weights - ref.reindex(t.weights.index)).max() < 0.005


def test_cal_y_star():
    p = Portfolio(weights=pd.Series([1.0], index=["X"]), exp_ret=0.15, sigma=0.20, sharpe=0.425)
    out = cal_allocations(p, RF, A=(2, 4, 8)).set_index("A")
    assert out.loc[4, "y_star"] == pytest.approx((0.15 - RF) / (4 * 0.04))
    assert out.loc[2, "y_star"] == pytest.approx(1.0)  # 1.0625 capped
    assert out.loc[8, "exp_ret"] == pytest.approx(RF + out.loc[8, "y_star"] * (0.15 - RF))
    assert out.loc[8, "sigma"] == pytest.approx(out.loc[8, "y_star"] * 0.20)


def test_unbalanced_lw_keeps_short_history_variance():
    from efc.portfolio.risk_models import lw_cov_unbalanced

    r = pd.DataFrame(rng.normal(0, 0.08, (60, 3)), columns=["A", "B", "C"])
    r.loc[:23, "C"] = np.nan  # only 36 months
    c = lw_cov_unbalanced(r)
    want = r["C"].var(ddof=1) * 12
    assert abs(c.loc["C", "C"] / want - 1) < 0.15
    assert np.all(np.linalg.eigvalsh(c.values) > 0)
