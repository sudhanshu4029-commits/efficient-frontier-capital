from datetime import date

import numpy as np
import pandas as pd
import pytest
from pypfopt import BlackLittermanModel

from efc.data.load import refresh
from efc.db import connect
from efc.portfolio.black_litterman import ViewSpec, bl_posterior, idzorek_omega, views_to_pq
from efc.portfolio.equilibrium import implied_lambda, implied_returns
from efc.portfolio.market_weights import market_weights, note_method

rng = np.random.default_rng(11)
ASSETS = ["TCS", "INFY", "WIPRO", "ITC", "HINDUNILVR"]


@pytest.fixture(scope="module")
def setup():
    a = rng.normal(size=(5, 5))
    cov = pd.DataFrame(a @ a.T / 20 + np.eye(5) * 0.02, index=ASSETS, columns=ASSETS)
    w = pd.Series([0.3, 0.25, 0.1, 0.2, 0.15], index=ASSETS)
    lam = 2.5
    return cov, w, lam, implied_returns(cov, w, lam)


VIEWS = [ViewSpec(kind="absolute", long=["TCS"], short=[], q=0.02, confidence=0.6),
         ViewSpec(kind="relative", long=["INFY"], short=["WIPRO"], q=0.03, confidence=0.4)]


def test_implied_lambda():
    r = pd.Series(rng.normal(0.008, 0.05, 120))
    assert implied_lambda(r) == pytest.approx(r.mean() / r.var(ddof=1))


def test_unconstrained_pi_recovers_market(setup):
    cov, w, lam, pi = setup
    assert np.allclose(np.linalg.solve(lam * cov.values, pi.values), w.values, atol=1e-6)


def test_no_views_returns_pi(setup):
    cov, _, _, pi = setup
    P, Q = views_to_pq([], ASSETS)
    out = bl_posterior(pi, cov, P, Q, np.zeros((0, 0)), tau=0.05)
    assert np.allclose(out.values, pi.values)


def test_pq_shapes(setup):
    P, Q = views_to_pq(VIEWS, ASSETS)
    assert P.shape == (2, 5) and list(Q) == [0.02, 0.03]
    assert P[1].tolist() == [0, 1, -1, 0, 0]


def test_matches_pypfopt(setup):
    cov, _, _, pi = setup
    P, Q = views_to_pq(VIEWS, ASSETS)
    om = idzorek_omega(VIEWS, cov, pi, tau=0.05)
    ours = bl_posterior(pi, cov, P, Q, om, tau=0.05)
    ref = BlackLittermanModel(cov, pi=pi, P=P, Q=Q, omega="idzorek", view_confidences=[0.6, 0.4],
                              tau=0.05).bl_returns()
    assert np.allclose(ours.values, ref.values, atol=1e-4)


def test_full_confidence_hits_view(setup):
    cov, _, _, pi = setup
    v = [ViewSpec(kind="absolute", long=["TCS"], short=[], q=0.02, confidence=1.0)]
    P, Q = views_to_pq(v, ASSETS)
    out = bl_posterior(pi, cov, P, Q, idzorek_omega(v, cov, pi, 0.05), tau=0.05)
    assert out["TCS"] == pytest.approx(0.02, abs=1e-4)


def test_market_weights(tmp_path, raw_dir):
    con = connect(tmp_path / "a.duckdb")
    refresh(con, raw_dir, download=False)
    w = market_weights(con, date(2025, 6, 30))
    assert w.sum() == pytest.approx(1.0) and (w > 0).all()
    assert set(w.index) == {"TCS", "INFY", "WIPRO", "HINDUNILVR", "ITC"}
    note_method(con)
    note_method(con)
    assert con.execute("select count(*) from decisions where key = 'market_weights_method'").fetchall()[0][0] == 1
