from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from efc.db import connect
from efc.portfolio.black_litterman import views_to_pq
from efc.views.schema import Source, View
from efc.views.store import active_views, add_human_view, get_view, save_view
from efc.views.to_bl import to_viewspec

T = datetime(2026, 12, 2, 12, 0)
SRC = Source(url="https://example.com/a", title="Q2 results", quote="Margin guidance was raised.", published_at=T - timedelta(days=1))


def _view(**kw):
    base = dict(kind="absolute", long=["TCS"], q=0.02, confidence=0.6, p_hit=0.6, rationale="r", sources=[SRC],
                as_of=T, source_type="human", analyst="Sudhanshu")
    return View(**(base | kw))


@pytest.fixture
def con(tmp_path):
    c = connect(tmp_path / "v.duckdb")
    for s in ("TCS", "INFY", "WIPRO"):
        c.execute("insert into universe values (?, ?, 'IT', 'IT', now())", [s, s])
    return c


@pytest.mark.parametrize("bad", [
    {"sources": []}, {"p_hit": 1.2}, {"confidence": -0.1}, {"long": []}, {"short": ["INFY"]},
    {"kind": "relative"}, {"kind": "relative", "short": ["TCS"]},
    {"sources": [SRC.model_copy(update={"published_at": T + timedelta(days=1)})]},
])
def test_invalid_views_are_refused(bad):
    with pytest.raises(ValidationError):
        _view(**bad)


def test_quote_limit_and_quant_needs_no_source():
    with pytest.raises(ValidationError):
        Source(url="u", title="t", quote="x" * 301, published_at=T)
    assert _view(source_type="quant", sources=[]).sources == []


def test_round_trip(con):
    v = _view(kind="relative", long=["INFY"], short=["WIPRO"])
    assert get_view(con, save_view(con, v)) == v


def test_views_are_immutable_and_superseded(con):
    old = _view()
    save_view(con, old)
    with pytest.raises(ValueError, match="immutable"):
        save_view(con, old.model_copy(update={"q": 0.05}))
    new = _view(q=0.05, supersedes=old.id, as_of=T + timedelta(days=3))
    save_view(con, new)
    assert con.execute("select count(*) from views").fetchall()[0][0] == 2
    assert get_view(con, old.id).status == "superseded" and get_view(con, old.id).q == 0.02
    assert [v.id for v in active_views(con, T + timedelta(days=4), {"human"})] == [new.id]
    assert [v.id for v in active_views(con, T + timedelta(days=1), {"human"})] == [old.id]  # what was active then


def test_superseding_an_unknown_view_fails(con):
    with pytest.raises(ValueError, match="nope"):
        save_view(con, _view(supersedes="nope"))
    assert con.execute("select count(*) from views").fetchall()[0][0] == 0


def test_active_views_filters(con):
    save_view(con, _view())
    save_view(con, _view(source_type="ai", analyst="it_analyst"))
    save_view(con, _view(status="rejected"))
    assert len(active_views(con, T, {"human"})) == 1
    assert len(active_views(con, T, {"human", "ai"})) == 2
    assert active_views(con, T - timedelta(seconds=1), {"human", "ai"}) == []
    assert active_views(con, T + timedelta(days=100), {"human"}) == []  # 3-month horizon is over


def test_to_viewspec_relative():
    spec = to_viewspec(_view(kind="relative", long=["INFY"], short=["WIPRO"], q=0.03, confidence=0.4))
    P, Q = views_to_pq([spec], ["TCS", "INFY", "WIPRO"])
    assert P.tolist() == [[0, 1, -1]] and Q.tolist() == [0.12] and spec.confidence == 0.4  # 3% over 3 months, annualised


YAML = """
kind: absolute
long: [TCS]
q: 0.02
confidence: 0.6
p_hit: 0.65
rationale: Guidance raised.
sources:
  - {url: "https://example.com/a", title: Q2, quote: Margin guidance was raised., published_at: 2026-12-01T10:00:00}
"""


def test_human_entry_locks_the_timestamp(con, tmp_path):
    f = tmp_path / "view.yaml"
    f.write_text(YAML)
    v = get_view(con, add_human_view(con, f, now=T))
    assert v.as_of == T and v.source_type == "human" and v.horizon_months == 3
    for extra in ("as_of: 2026-11-01T00:00:00\n", "source_type: ai\n", "status: active\n"):
        f.write_text(YAML + extra)
        with pytest.raises(ValueError, match=extra.split(":")[0]):
            add_human_view(con, f, now=T)


def test_human_entry_checks_the_symbol(con, tmp_path):
    f = tmp_path / "view.yaml"
    f.write_text(YAML.replace("[TCS]", "[TSC]"))
    with pytest.raises(ValueError, match="TSC"):
        add_human_view(con, f, now=T)


def test_source_time_with_a_zone_becomes_ist():
    s = Source(url="u", title="t", quote="q", published_at="2026-12-01T06:00:00+00:00")
    assert s.published_at == datetime(2026, 12, 1, 11, 30)
    assert _view(sources=[s]).sources[0].published_at.tzinfo is None
