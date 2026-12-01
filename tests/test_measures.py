from datetime import date

import numpy as np
import pandas as pd
import pytest

from efc import DISCLAIMER
from efc.performance.bootstrap import sharpe_ci
from efc.performance.measures import measures

RP = pd.Series([0.02, -0.01, 0.03, 0.015, -0.02, 0.01, 0.025, -0.005, 0.012, 0.0, 0.018, -0.012])
RM = pd.Series([0.015, -0.012, 0.02, 0.01, -0.025, 0.012, 0.02, -0.01, 0.01, 0.002, 0.015, -0.01])
RF = pd.Series([0.005] * 12)


def test_measures_hand_computed():
    m = measures(RP, RM, RF)
    ex, exm, act = (RP - RF).values, (RM - RF).values, (RP - RM).values
    sd = ex.std(ddof=1)
    assert m["ann_return"] == pytest.approx(RP.mean() * 12, abs=1e-6)
    assert m["ann_vol"] == pytest.approx(RP.std(ddof=1) * np.sqrt(12), abs=1e-6)
    assert m["sharpe"] == pytest.approx(ex.mean() * 12 / (sd * np.sqrt(12)), abs=1e-6)
    down = np.sqrt(np.mean(np.minimum(ex, 0) ** 2))
    assert m["sortino"] == pytest.approx(ex.mean() * 12 / (down * np.sqrt(12)), abs=1e-6)
    beta = np.cov(ex, exm, ddof=1)[0, 1] / exm.var(ddof=1)
    alpha = ex.mean() - beta * exm.mean()
    assert m["beta"] == pytest.approx(beta, abs=1e-6)
    assert m["jensen_alpha"] == pytest.approx(alpha * 12, abs=1e-6)
    assert m["treynor"] == pytest.approx(ex.mean() * 12 / beta, abs=1e-6)
    te = act.std(ddof=1) * np.sqrt(12)
    assert m["tracking_error"] == pytest.approx(te, abs=1e-6)
    assert m["info_ratio"] == pytest.approx(act.mean() * 12 / te, abs=1e-6)
    sm = exm.std(ddof=1) * np.sqrt(12)
    assert m["m2"] == pytest.approx(RF.mean() * 12 + m["sharpe"] * sm, abs=1e-6)
    nav = np.cumprod(1 + RP.values)
    peak = np.maximum.accumulate(np.r_[1.0, nav])[1:]
    assert m["max_drawdown"] == pytest.approx((nav / peak - 1).min(), abs=1e-6)
    assert "t_alpha" in m


def test_sharpe_ci_contains_point():
    rng = np.random.default_rng(1)
    r = pd.Series(rng.normal(0.01, 0.04, 120))
    rf = pd.Series(0.005, index=r.index)
    lo, hi = sharpe_ci(r, rf, n_boot=1000, block=6, level=0.90, seed=1)
    point = measures(r, r * 0.9, rf)["sharpe"]
    assert lo < point < hi


def test_factsheet_has_disclaimer(tmp_path):
    from efc.performance.factsheet import factsheet

    idx = pd.date_range("2024-01-31", periods=12, freq="ME")
    navs = pd.DataFrame({"month_end": idx, "B": np.cumprod(1 + RP.values), "A": np.cumprod(1 + RM.values)})
    p = factsheet(None, "B", date(2024, 12, 31), navs=navs, rf=RF.values, out_dir=tmp_path)
    assert p.name == "factsheet_B_202412.html"
    assert DISCLAIMER in p.read_text(encoding="utf-8")
