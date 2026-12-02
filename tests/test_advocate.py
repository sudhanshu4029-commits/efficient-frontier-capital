import json
from datetime import datetime, timedelta

import pytest

from efc.db import connect
from efc.desks.advocate import apply_challenge, challenge
from efc.llm import LLMUnavailable
from efc.llm.gateway import configure
from efc.llm.providers.fake import FakeProvider
from efc.views.schema import Source, View
from efc.views.store import active_views, get_view

T = datetime(2026, 12, 2, 9)
SRC = [Source(url=f"https://x/{i}", title="t", quote=f"quote {i}", published_at=T - timedelta(days=1)) for i in (1, 2)]
CFG = {"prompt_version": "p", "tiers": {"advocate": {"provider": "fake", "model": "m", "max_retries": 0}},
       "providers": {"fake": {"default_model": "m"}}}


def _view(kind="ai", c=0.6):
    return View(kind="absolute", long=["INFY"], q=0.02, confidence=c, p_hit=0.6, rationale="r", sources=SRC, as_of=T,
                source_type=kind, analyst="x")


@pytest.fixture
def con(tmp_path):
    return connect(tmp_path / "d.duckdb")


@pytest.fixture
def fake(con, monkeypatch):
    monkeypatch.delenv("EFC_LLM_PROVIDER", raising=False)
    f = FakeProvider("fake")
    configure(con=con, config=CFG, providers={"fake": f})
    yield f
    configure(reset=True)


def _reply(strength, refs=(2,)):
    return json.dumps({"counter_case": "Already priced in.", "strength": strength, "source_numbers": list(refs)})


@pytest.mark.parametrize(("strength", "left"), [("strong", 0.3), ("moderate", 0.45), ("weak", 0.6)])
def test_ai_view_is_cut_by_strength(con, fake, strength, left):
    fake.script([_reply(strength)])
    v = _view()
    out = apply_challenge(con, v, challenge(v))
    assert out.confidence == pytest.approx(left) and out.q == v.q
    assert [a.id for a in active_views(con, T, {"ai"})] == [out.id]
    assert get_view(con, v.id).confidence == 0.6  # the original stays on record
    assert (out.supersedes == v.id) == (strength != "weak")


def test_human_view_is_never_cut(con, fake):
    fake.script([_reply("strong")])
    v = _view("human")
    ch = challenge(v)
    assert apply_challenge(con, v, ch) == v
    assert active_views(con, T, {"human"}) == [v]
    assert con.execute("select view_id, strength, counter_case from challenges").fetchall() == [(v.id, "strong", "Already priced in.")]


def test_sources_come_from_the_view(fake):
    fake.script([_reply("strong", (2, 7, 0))])
    assert challenge(_view()).sources == [SRC[1]]


def test_model_down_raises_for_the_caller(fake):
    fake.raise_unavailable()
    with pytest.raises(LLMUnavailable):
        challenge(_view())
