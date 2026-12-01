from datetime import date

import numpy as np
import pandas as pd
import pytest

from efc.db import connect, insert_df
from efc.quant.capm import capm_expected, sml_alpha
from efc.quant.factor_model import four_factor
from efc.quant.momentum import momentum_12_1
from efc.quant.scl import run_scl, scl

rng = np.random.default_rng(42)


def test_scl_recovers_beta():
    r_m = pd.Series(rng.normal(0.01, 0.05, 120))
    r_i = 0.01 + 1.2 * r_m + rng.normal(0, 0.01, 120)
    res = scl(r_i, r_m)
    assert abs(res.beta - 1.2) < 0.05 and res.n == 120 and 0 < res.r2 <= 1


@pytest.fixture
def con(tmp_path):
    c = connect(tmp_path / "q.duckdb")
    me = pd.date_range("2015-01-31", periods=72, freq="ME")
    mkt = rng.normal(0.01, 0.05, 72)
    rows = []
    for s, b in [("AAA", 0.8), ("BBB", 1.3)]:
        rows += [(d, s, 0.005 + b * m + rng.normal(0, 0.01)) for d, m in zip(me, mkt)]
    rows += [(d, "NEWCO", m) for d, m in zip(me[-20:], mkt[-20:])]
    insert_df(c, "insert into returns_monthly select month_end::DATE, symbol, ret, now() from _df",
              pd.DataFrame(rows, columns=["month_end", "symbol", "ret"]))
    insert_df(c, "insert into benchmark select month_end::DATE, 0, ret, 't', now() from _df",
              pd.DataFrame({"month_end": me, "ret": mkt + 0.005}))
    insert_df(c, "insert into rf select month_end::DATE, 0.005, 't', now() from _df",
              pd.DataFrame({"month_end": me}))
    # flagged, unreviewed month for BBB must be dropped
    c.execute("insert into data_flags values (?, 'BBB', 'abs_ret_gt_50pct', 0.9, false, now())",
              [me[-1].date()])
    return c


def test_short_history_excluded(con):
    out = run_scl(con, date(2020, 12, 31), window=60, min_obs=36)
    assert "NEWCO" not in out.index
    assert set(out.index) == {"AAA", "BBB"}
    assert abs(out.loc["BBB", "beta"] - 1.3) < 0.1
    assert out.loc["AAA", "n"] == 60 and out.loc["BBB", "n"] == 59


def test_run_scl_uses_only_past(con):
    early = run_scl(con, date(2019, 12, 31))
    assert early.loc["AAA", "n"] == 60
    con.execute("update returns_monthly set ret = 99 where month_end > '2019-12-31'")
    assert run_scl(con, date(2019, 12, 31)).loc["AAA", "beta"] == pytest.approx(early.loc["AAA", "beta"])


def test_capm_and_sml():
    assert capm_expected(1.2, 0.005, 0.006) == pytest.approx(0.005 + 1.2 * 0.006)
    assert sml_alpha(0.02, 0.0122) == pytest.approx(0.0078)


def test_momentum_no_lookahead():
    me = pd.date_range("2019-01-31", "2020-12-31", freq="ME")
    rets = pd.DataFrame([(d, s, rng.normal(0.01, 0.05)) for d in me for s in ["A", "B"]],
                        columns=["month_end", "symbol", "ret"])
    m1 = momentum_12_1(rets, date(2020, 12, 31))
    rets.loc[rets["month_end"] == "2020-12-31", "ret"] = 5.0
    rets.loc[rets["month_end"] == "2020-11-30", "ret"] = 5.0
    m2 = momentum_12_1(rets, date(2020, 12, 31))
    pd.testing.assert_series_equal(m1, m2)
    window = rets[(rets.month_end >= "2019-12-31") & (rets.month_end <= "2020-10-31") & (rets.symbol == "A")]
    assert len(window) == 11
    assert m1["A"] == pytest.approx(np.prod(1 + window["ret"]) - 1)


def test_four_factor_recovers():
    n = 240
    f = pd.DataFrame({"mkt_rf": rng.normal(0.01, 0.05, n), "smb": rng.normal(0, 0.03, n),
                      "hml": rng.normal(0, 0.03, n), "wml": rng.normal(0, 0.03, n)})
    y = 0.002 + 1.0 * f.mkt_rf + 0.5 * f.smb - 0.3 * f.hml + 0.2 * f.wml + rng.normal(0, 0.005, n)
    r = four_factor(y, f)
    for got, want in [(r.b_mkt, 1.0), (r.s_smb, 0.5), (r.h_hml, -0.3), (r.w_wml, 0.2)]:
        assert abs(got - want) < 0.05
