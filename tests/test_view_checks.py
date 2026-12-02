from datetime import datetime, timedelta

import pytest

from efc.db import connect
from efc.views.checks import check_view, merge_duplicates
from efc.views.schema import Source, View

D = datetime(2026, 12, 7, 9)


def _view(**kw):
    when = kw.pop("as_of", D - timedelta(hours=1))
    url, quote = kw.pop("url", "https://x/1"), kw.pop("quote", "Margin guidance was raised to 23%")
    src = [Source(url=url, title="t", quote=quote, published_at=when - timedelta(hours=1))]
    base = dict(kind="absolute", long=["TCS"], q=0.02, confidence=0.6, p_hit=0.6, rationale="r", sources=src, as_of=when,
                source_type="ai", analyst="a")
    return View(**(base | kw))


@pytest.fixture
def con(tmp_path):
    c = connect(tmp_path / "c.duckdb")
    p = tmp_path / "t.txt"
    p.write_text("The board met. Margin guidance   was raised to 23% for the year.", encoding="utf-8")
    c.execute("insert into events_raw values ('https://x/1', 'nse', 't', 'TCS', ?, ?, ?, 'labelled', NULL)", [D, D, str(p)])
    return c


def test_good_view_passes_unchanged(con):
    r = check_view(con, _view(as_of=D - timedelta(seconds=1)), D)
    assert r.ok and r.reasons == [] and r.adjusted.confidence == pytest.approx(0.6, abs=1e-4)


def test_view_after_the_decision_is_rejected(con):
    r = check_view(con, _view(as_of=D + timedelta(minutes=1)), D)
    assert not r.ok and "after the decision" in r.reasons[0]
    assert not check_view(con, _view(as_of=D), D).ok


@pytest.mark.parametrize(("q", "h", "want"), [(0.12, 3, 0.08), (-0.12, 3, -0.08), (0.12, 6, 0.12), (0.05, 1, 0.08 / 3)])
def test_q_cap_scales_with_horizon(con, q, h, want):
    r = check_view(con, _view(q=q, horizon_months=h), D)
    assert r.ok and r.adjusted.q == pytest.approx(want)


def test_confidence_halves_in_thirty_days(con):
    r = check_view(con, _view(as_of=D - timedelta(days=30)), D)
    assert r.ok and r.adjusted.confidence == pytest.approx(0.3)


def test_expired_view_is_rejected(con):
    assert not check_view(con, _view(as_of=D - timedelta(days=95)), D).ok


def test_missing_quote_is_rejected(con):
    r = check_view(con, _view(quote="Margins will triple next year"), D)
    assert not r.ok and "quote" in r.reasons[0]


def test_unknown_source_is_rejected_for_ai_only(con):
    assert not check_view(con, _view(url="https://elsewhere/9"), D).ok
    assert check_view(con, _view(url="https://elsewhere/9", source_type="human"), D).ok
    assert not check_view(con, _view(url="my notes", source_type="human"), D).ok


def test_purged_text_falls_back_to_the_verified_event_quote(con, tmp_path):
    (tmp_path / "t.txt").unlink()
    assert not check_view(con, _view(), D).ok
    con.execute("insert into events values ('e', 'TCS', 'guidance_change', 'high', 's', 'Margin guidance was raised to 23%', ?, ['https://x/1'], now())", [D])
    assert check_view(con, _view(), D).ok


def test_merge_duplicates():
    a, b = _view(q=0.02, confidence=0.6), _view(q=0.05, confidence=0.3, url="https://x/2")
    other = _view(long=["INFY"])
    out = merge_duplicates([a, b, other])
    assert len(out) == 2
    m = next(v for v in out if v.long == ["TCS"])
    assert m.q == pytest.approx((0.02 * 0.6 + 0.05 * 0.3) / 0.9) and m.confidence == 0.6
    assert {s.url for s in m.sources} == {"https://x/1", "https://x/2"}


def test_merge_keeps_source_types_apart_and_puts_horizons_on_one_basis():
    assert len(merge_duplicates([_view(), _view(source_type="human")])) == 2
    (m,) = merge_duplicates([_view(q=0.02, horizon_months=3), _view(q=0.04, horizon_months=6)])
    assert m.q == pytest.approx(0.02) and m.horizon_months == 3


def test_side_order_does_not_matter():
    a = _view(kind="relative", long=["TCS", "INFY"], short=["WIPRO"])
    assert len(merge_duplicates([a, _view(kind="relative", long=["INFY", "TCS"], short=["WIPRO"])])) == 1
