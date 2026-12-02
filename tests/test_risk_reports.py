from datetime import date

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

from efc.db import insert_df
from efc.risk.monitor import monitor
from efc.risk.stress import scenarios, stress
from efc.risk.var import hist_var, param_var
from tests.test_walkforward import SYMS, build


def test_param_var_single_asset():
    w = pd.Series({"A": 1.0})
    v = param_var(w, pd.DataFrame({"A": {"A": 0.05**2}}), pd.Series({"A": 0.01}))
    assert v == pytest.approx(norm.ppf(0.95) * 0.05 - 0.01, abs=1e-9)  # a loss, as a positive number
    assert v == pytest.approx(1.645 * 0.05 - 0.01, abs=1e-5)


def test_hist_var_is_the_fifth_percentile():
    r = pd.DataFrame({"A": np.arange(-50, 50) / 1000})
    assert hist_var(pd.Series({"A": 1.0}), r) == pytest.approx(-np.percentile(r["A"], 5))


def test_hist_var_handles_a_short_history():
    r = pd.DataFrame({"A": [-0.1, 0.0, 0.1, 0.02] * 10, "B": [np.nan] * 20 + [0.0] * 20})
    v = hist_var(pd.Series({"A": 0.5, "B": 0.5}), r)
    assert 0.04 < v <= 0.1  # months without B use A alone, scaled up


@pytest.fixture
def con(tmp_path):
    c = build(tmp_path / "r.duckdb")
    insert_df(c, "insert into factors select month_end::DATE, ret, 0.01 * (row_number() over () % 3), 0.01 * (row_number() over () % 5), "
                 "0.01 * (row_number() over () % 7), 't', now() from _df", c.execute("select month_end, ret from benchmark order by 1").df())
    return c


WINDOW = {"w": {"start": date(2016, 1, 4), "end": date(2016, 3, 1)}}


def test_stress_replays_the_window(con):
    p = con.execute("select symbol, date, adj_close p from prices_daily where symbol in ('S00','S01')").df().pivot(index="date", columns="symbol", values="p")
    want = 0.5 * (p.loc["2016-03-01"] / p.loc["2016-01-04"] - 1).sum()
    assert stress(pd.Series({"S00": 0.5, "S01": 0.5}), con, "w", WINDOW) == pytest.approx(want)


def test_name_without_history_moves_with_the_index(con):
    idx = con.execute("select level from benchmark_daily where date in ('2016-01-04','2016-03-01') order by date").df()["level"]
    con.execute("delete from prices_daily where symbol = 'S00' and date < '2018-01-01'")
    assert stress(pd.Series({"S00": 1.0}), con, "w", WINDOW, betas=pd.Series({"S00": 1.5})) == pytest.approx(1.5 * (idx[1] / idx[0] - 1))


def test_sector_shock_hits_the_largest_sector(con):
    w = pd.Series({"S00": 0.3, "S06": 0.2, "S01": 0.5 - 0.1, "S02": 0.1})  # S00 and S06 share a sector: 50%
    assert stress(w, con, "sector_shock") == pytest.approx(-0.20 * 0.5)


def test_configured_scenarios():
    assert set(scenarios()) == {"gfc_2008", "taper_2013", "covid_2020", "sector_shock"}
    assert scenarios()["gfc_2008"]["start"] == date(2008, 9, 1)


def _book(con, navs):
    days = [r[0] for r in con.execute("select distinct date from prices_daily order by 1 desc limit ?", [len(navs)]).fetchall()][::-1]
    for d, n in zip(days, navs, strict=True):
        con.execute("insert into nav values ('B', ?, ?, now())", [d, n])
        con.execute("insert into cash values ('B', ?, 0, now())", [d])
    for s in SYMS[:25]:
        p = con.execute("select close from prices_daily where symbol = ? and date = ?", [s, days[-1]]).fetchall()[0][0]
        con.execute("insert into positions values ('B', ?, ?, ?, ?, ?, now())", [days[-1], s, int(40000 / p), p, 40000.0])
    return days[-1]


def test_monitor_report(con):
    last = _book(con, [100.0, 110.0, 99.0])
    r = monitor(con, "B", last, {"w": WINDOW["w"]})
    assert r.drawdown == pytest.approx(0.1) and not r.review_required and r.breaches == []
    assert r.var_h > 0 and r.var_p > 0 and len(r.top5) == 5
    assert sum(r.sector_weights.values()) == pytest.approx(1)
    assert r.factor_exposures["mkt"] == pytest.approx(1.0, abs=0.35) and "w" in r.stress


@pytest.mark.parametrize(("low", "flag"), [(93.6, False), (93.5, True)])
def test_fifteen_percent_drawdown_needs_review(con, low, flag):
    r = monitor(con, "B", _book(con, [100.0, 110.0, low]), {})
    assert r.review_required is flag
    assert any("drawdown" in b for b in r.breaches) is flag


def test_empty_book_is_none(con):
    assert monitor(con, "H", date(2020, 12, 31), {}) is None


def test_risk_is_a_share_of_nav_not_of_the_invested_part(con):
    last = _book(con, [1_000_000.0])  # 25 positions of about 40,000 each
    full = monitor(con, "B", last, {"s": {"largest_sector": -0.2}})
    con.execute("update nav set nav_inr = 2000000")
    half = monitor(con, "B", last, {"s": {"largest_sector": -0.2}})
    assert half.var_h == pytest.approx(full.var_h / 2, rel=0.01) and half.stress["s"] == pytest.approx(full.stress["s"] / 2, rel=0.01)


def test_stress_without_index_history_is_nan_not_a_crash(con):
    con.execute("delete from benchmark_daily where date < '2018-01-01'")
    con.execute("delete from prices_daily where symbol = 'S00' and date < '2018-01-01'")
    assert np.isnan(stress(pd.Series({"S00": 1.0}), con, "w", WINDOW))
