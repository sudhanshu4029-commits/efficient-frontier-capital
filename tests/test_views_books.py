from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from efc.config import get_settings
from efc.portfolio.black_litterman import ViewSpec
from efc.portfolio.strategy_b import b_target
from efc.views.momentum import momentum_views
from efc.views.schema import Source, View
from efc.views.store import save_view
from efc.views.to_bl import BOOK_SOURCES, book_mu, book_target, views_for_book
from tests.test_walkforward import SYMS, build

AS_OF = date(2020, 11, 30)
D = datetime(2020, 12, 1, 9)
S = get_settings()


@pytest.fixture
def con(tmp_path):
    return build(tmp_path / "b.duckdb")


def _save(con, kind, sym, q=0.06, c=0.9):
    src = [Source(url="https://x/1", title="t", quote="Guidance was raised today", published_at=D - timedelta(days=1))]
    return save_view(con, View(kind="absolute", long=[sym], q=q, confidence=c, p_hit=0.6, rationale="r", sources=src,
                               as_of=D - timedelta(hours=1), source_type=kind, analyst="a"))


def test_momentum_view_is_decile_long_short(con):
    (v,) = momentum_views(con, D)
    assert (v.kind, v.q, v.horizon_months, v.confidence, v.source_type) == ("relative", 0.02, 3, 0.30, "quant")
    assert len(v.long) == len(v.short) == 3  # a tenth of 30 names
    r = con.execute("select symbol, month_end, ret from returns_monthly where month_end between '2019-12-31' and '2020-10-31'").df()
    total = (1 + r["ret"]).groupby(r["symbol"]).prod().sort_values()
    assert set(v.long) == set(total.index[-3:]) and set(v.short) == set(total.index[:3])


def test_momentum_ignores_the_last_month_and_later(con):
    before = momentum_views(con, D)[0]
    con.execute("update returns_monthly set ret = 5 where month_end > '2020-10-31' and symbol < 'S10'")
    after = momentum_views(con, D)[0]
    assert (before.long, before.short) == (after.long, after.short)


def test_no_momentum_view_without_enough_names(con):
    con.execute("delete from returns_monthly where symbol > 'S05'")
    assert momentum_views(con, D) == []


def test_book_sources():
    assert BOOK_SOURCES == {"B": set(), "C": {"quant"}, "D": {"ai"}, "E": {"ai", "quant"}, "H": {"human"},
                            "HE": {"human", "ai", "quant"}}


def test_each_book_sees_only_its_views(con):
    _save(con, "human", "S01")
    _save(con, "ai", "S02")
    con.execute("insert into events values ('e', 'S02', 'guidance_change', 'high', 's', 'Guidance was raised today', ?, ['https://x/1'], now())", [D])
    got = {b: views_for_book(con, b, AS_OF, D) for b in BOOK_SOURCES}
    assert {b: len(v) for b, v in got.items()} == {"B": 0, "C": 1, "D": 1, "E": 2, "H": 1, "HE": 3}
    assert got["H"][0].long == ["S01"] and got["H"][0].q == pytest.approx(0.06 * 4)  # annual
    with pytest.raises(KeyError):
        views_for_book(con, "Z", AS_OF, D)


def test_rejected_view_is_left_out_and_logged(con):
    _save(con, "ai", "S02")  # its quote is in no stored filing
    assert views_for_book(con, "D", AS_OF, D) == []
    assert con.execute("select count(*) from audit_log where step = 'view_check' and status = 'rejected'").fetchall()[0][0] == 1


def test_absolute_q_is_excess_over_equilibrium():
    a = ["X", "Y"]
    cov = pd.DataFrame([[0.04, 0.01], [0.01, 0.09]], a, a)
    pi = pd.Series([0.05, 0.08], a)
    sure = [ViewSpec("absolute", ["X"], [], 0.03, 1.0)]
    assert book_mu(pi, cov, sure, 0.05)["X"] == pytest.approx(0.08)  # Π + q
    assert book_mu(pi, cov, [ViewSpec("absolute", ["X"], [], 0.0, 1.0)], 0.05).tolist() == pytest.approx(pi.tolist())
    rel = book_mu(pi, cov, [ViewSpec("relative", ["X"], ["Y"], 0.02, 1.0)], 0.05)
    assert rel["X"] - rel["Y"] == pytest.approx(0.02)
    assert book_mu(pi, cov, [], 0.05).equals(pi)
    assert book_mu(pi, cov, [ViewSpec("absolute", ["GONE"], [], 0.5, 1.0)], 0.05).equals(pi)


def test_book_b_is_exactly_strategy_b(con):
    _save(con, "human", "S01")
    b, _ = b_target(con, AS_OF, None, S)
    got, _, _ = book_target(con, "B", AS_OF, D, None, S)
    pd.testing.assert_series_equal(got.weights, b.weights)


def test_weights_tilt_only_toward_confident_views(con):
    b, _ = b_target(con, AS_OF, None, S)
    sym = next(s for s in SYMS if 0.011 < b.weights.get(s, 0) < 0.05)
    _save(con, "human", sym, c=0.95)
    high = book_target(con, "H", AS_OF, D, None, S)[0].weights
    con.execute("update views set confidence = 0.02")
    low = book_target(con, "H", AS_OF, D, None, S)[0].weights
    assert high[sym] > b.weights[sym] + 0.01
    assert abs(low.get(sym, 0) - b.weights[sym]) < 0.5 * (high[sym] - b.weights[sym])
    assert np.isclose(high.sum(), 1)


def test_recent_listing_does_not_remove_the_momentum_view(con):
    con.execute("update returns_monthly set ret = 0.5 where symbol = 'S05' and month_end >= '2019-12-31'")  # top of the ranking
    con.execute("delete from returns_monthly where symbol = 'S05' and month_end < '2019-06-30'")  # but only 18 months old
    r, x, specs = book_target(con, "C", AS_OF, D, None, S)
    assert "S05" not in x.cov.index and len(specs) == 1 and "S05" not in specs[0].long
    assert not r.weights.equals(b_target(con, AS_OF, None, S)[0].weights)


def test_view_on_an_inestimable_name_is_logged(con):
    con.execute("delete from returns_monthly where symbol = 'S05' and month_end < '2019-06-30'")
    _save(con, "human", "S05")
    assert book_target(con, "H", AS_OF, D, None, S)[2] == []
    assert con.execute("select count(*) from audit_log where step = 'view_check' and status = 'not_estimable'").fetchall()[0][0] == 1


def test_momentum_view_does_not_decay_over_a_weekend(con):
    (v,) = views_for_book(con, "C", AS_OF, datetime(2020, 12, 3, 9))
    assert v.confidence == pytest.approx(0.30, abs=1e-5)
