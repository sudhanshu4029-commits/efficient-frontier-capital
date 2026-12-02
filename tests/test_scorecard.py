import json
from datetime import date, datetime

import pytest

from efc.quant.scl import run_scl
from efc.views.schema import Source, View
from efc.views.scorecard import resolve_views, score_views
from efc.views.store import save_view
from tests.test_walkforward import build

T = datetime(2020, 6, 1, 10, 0)
END = date(2020, 12, 31)


@pytest.fixture
def con(tmp_path):
    return build(tmp_path / "s.duckdb")


def _view(**kw):
    when = kw.get("as_of", T)
    src = [Source(url="https://x/1", title="t", quote="q", published_at=when)]
    base = dict(kind="relative", long=["S01"], short=["S02"], q=0.02, confidence=0.5, p_hit=0.6, rationale="r", sources=src, as_of=T,
                source_type="human", analyst="S")
    return View(**(base | kw))


def _move(con, sym, pct, a="2020-06-01", b="2020-09-01"):
    """Make the symbol's price move exactly pct between the two closes."""
    con.execute("update prices_daily set adj_close = 100 where symbol = ? and date = ?", [sym, a])
    con.execute("update prices_daily set adj_close = ? where symbol = ? and date = ?", [100 * (1 + pct), sym, b])


def test_toy_set_matches_hand_calculation(con):
    for s, m in (("S01", 0.10), ("S02", 0.02), ("S03", -0.05), ("S04", 0.01)):
        _move(con, s, m)
    save_view(con, _view(p_hit=0.7))  # +8%: hit
    save_view(con, _view(long=["S03"], short=["S04"], p_hit=0.6))  # −6%: miss
    save_view(con, _view(long=["S03"], short=["S04"], q=-0.02, p_hit=0.9))  # −6% as said: hit
    save_view(con, _view(long=["S01", "S03"], short=["S02", "S04"], p_hit=0.4))  # +2.5% − 1.5% = +1%: hit
    r = score_views(con, END).loc[("human", "S")]
    assert (r["n"], r["hit_rate"]) == (4, 0.75)
    assert r["brier"] == pytest.approx((0.3**2 + 0.6**2 + 0.1**2 + 0.6**2) / 4)
    assert r["mean_realised"] == pytest.approx((0.08 - 0.06 - 0.06 + 0.01) / 4) and r["mean_q"] == pytest.approx(0.01)
    assert (r["n 0.6-0.7"], r["hit 0.6-0.7"], r["n 0.7-0.8"], r["hit 0.7-0.8"], r["n 0.8-1.0"], r["n 0.0-0.5"]) == (1, 0, 1, 1, 1, 1)


def test_unfinished_and_rejected_views_are_left_out(con):
    save_view(con, _view(as_of=datetime(2020, 11, 2, 10)))
    save_view(con, _view(status="rejected"))
    assert score_views(con, END).empty


def test_absolute_view_is_measured_beyond_its_market_risk(con):
    save_view(con, _view(kind="absolute", long=["S01"], short=[]))
    beta = run_scl(con, T.date()).loc["S01", "beta"]
    p = con.execute("select adj_close from prices_daily where symbol = 'S01' and date in ('2020-06-01', '2020-09-01') order by date").df()["adj_close"]
    m = con.execute("select level from benchmark_daily where date in ('2020-06-01', '2020-09-01') order by date").df()["level"]
    rf = 1.005**3 - 1
    want = p[1] / p[0] - 1 - (rf + beta * (m[1] / m[0] - 1 - rf))
    assert resolve_views(con, END)["realised"].iloc[0] == pytest.approx(want)


def test_entry_after_the_close_starts_from_the_next_session(con):
    save_view(con, _view(as_of=datetime(2020, 6, 1, 16, 0)))
    save_view(con, _view(as_of=datetime(2020, 6, 1, 15, 0)))
    assert sorted(resolve_views(con, END)["start"].tolist()) == [date(2020, 6, 1), date(2020, 6, 2)]


def test_withdrawn_view_is_scored_when_withdrawn_and_the_cut_copy_once(con):
    old = _view()
    save_view(con, old)
    save_view(con, _view(q=0.05, supersedes=old.id, as_of=datetime(2020, 7, 1, 10)))
    ai = _view(source_type="ai", analyst="desk")
    save_view(con, ai)
    save_view(con, ai.model_copy(update={"id": "v_cut", "confidence": 0.25, "supersedes": ai.id}))
    r = resolve_views(con, END).set_index("id")
    assert r.loc[old.id, "end"] == date(2020, 7, 1) and len(r) == 3 and "v_cut" in r.index and ai.id not in r.index


def test_momentum_views_are_scored_from_the_decisions_that_used_them(con):
    v = _view(id="mom_20200601", source_type="quant", sources=[], analyst="momentum_12_1", p_hit=0.55)
    for book in ("C", "E"):
        con.execute("insert into cycle_steps values ('2020-06-01', 'CONSTRUCT', ?, 'ok', ?, now())", [book, json.dumps({"views": [v.model_dump(mode="json")]})])
    assert score_views(con, END).loc[("quant", "momentum_12_1"), "n"] == 1


def test_view_with_a_name_whose_prices_stop_is_counted_as_unscored(con):
    save_view(con, _view())
    save_view(con, _view(long=["S03"], short=["S04"]))
    save_view(con, _view(long=["S05"], short=["S06"]))
    con.execute("delete from prices_daily where symbol = 'S03'")
    con.execute("delete from prices_daily where symbol = 'S06' and date > '2020-06-20'")
    r = score_views(con, END).loc[("human", "S")]
    assert (r["n"], r["unscored"]) == (1, 2)


def test_a_source_with_nothing_scorable_still_shows(con):
    save_view(con, _view())
    con.execute("delete from prices_daily where symbol = 'S02'")
    r = score_views(con, END).loc[("human", "S")]
    assert (r["n"], r["unscored"]) == (0, 1)
