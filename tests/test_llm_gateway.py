import pytest
from pydantic import BaseModel

from efc.db import connect
from efc.llm import LLMUnavailable, generate, generate_text
from efc.llm.gateway import configure
from efc.llm.providers.fake import FakeProvider


class Label(BaseModel):
    type: str


CFG = {
    "prompt_version": "test-1",
    "monthly_token_budget": 1000,
    "tiers": {
        "triage": {"provider": "fake", "model": "m1", "fallback": ["fake2:m2"], "max_retries": 2},
    },
    "providers": {"fake": {"default_model": "m1"}, "fake2": {"default_model": "m2"}},
}
MSG = [{"role": "user", "content": "label this"}]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("EFC_LLM_PROVIDER", raising=False)
    con = connect(tmp_path / "t.duckdb")
    fake, fake2 = FakeProvider("fake"), FakeProvider("fake2")
    configure(con=con, config=CFG, providers={"fake": fake, "fake2": fake2})
    yield con, fake, fake2
    configure(reset=True)


def test_valid_json_parsed(env):
    _, fake, _ = env
    fake.script(['{"type":"results"}'])
    assert generate("triage", "sys", MSG, schema=Label).type == "results"


def test_fenced_json_parsed(env):
    _, fake, _ = env
    fake.script(['```json\n{"type":"results"}\n```'])
    assert generate("triage", "sys", MSG, schema=Label).type == "results"


def test_retry_then_success(env):
    _, fake, _ = env
    fake.script(["not json", '{"type":"results"}'])
    assert generate("triage", "sys", MSG, schema=Label).type == "results"
    assert fake.calls == 2
    assert "not json" in str(fake.last_messages) or len(fake.last_messages) > 1


def test_fallback_on_unavailable(env):
    _, fake, fake2 = env
    fake.raise_unavailable()
    fake2.script(['{"type":"results"}'])
    assert generate("triage", "sys", MSG, schema=Label).type == "results"
    assert fake2.calls == 1


def test_fallback_after_retries_exhausted(env):
    _, fake, fake2 = env
    fake.script(["bad", "bad", "bad"])
    fake2.script(['{"type":"guidance"}'])
    assert generate("triage", "sys", MSG, schema=Label).type == "guidance"
    assert fake.calls == 3


def test_all_fail_raises(env):
    _, fake, fake2 = env
    fake.raise_unavailable()
    fake2.raise_unavailable()
    with pytest.raises(LLMUnavailable):
        generate("triage", "sys", MSG, schema=Label)


def test_cache_hit_skips_provider(env):
    _, fake, _ = env
    fake.script(['{"type":"results"}', '{"type":"other"}'])
    generate("triage", "sys", MSG, schema=Label)
    assert generate("triage", "sys", MSG, schema=Label).type == "results"
    assert fake.calls == 1


def test_env_forces_provider(env, monkeypatch):
    _, fake, fake2 = env
    monkeypatch.setenv("EFC_LLM_PROVIDER", "fake2")
    fake2.script(['{"type":"results"}'])
    generate("triage", "sys", MSG, schema=Label)
    assert fake2.calls == 1 and fake.calls == 0


def test_usage_logged(env):
    con, fake, _ = env
    fake.script(['{"type":"results"}'])
    generate("triage", "sys", MSG, schema=Label)
    assert con.execute("select count(*) from llm_usage where ok").fetchone()[0] == 1


def test_generate_text(env):
    _, fake, _ = env
    fake.script(["A memo."])
    assert generate_text("triage", "sys", MSG) == "A memo."


def test_empty_text_is_failure_not_cached(env):
    con, fake, fake2 = env
    fake.script(["", "  ", ""])
    fake2.script(["Real memo."])
    assert generate_text("triage", "sys", MSG) == "Real memo."
    assert con.execute("select count(*) from llm_cache where trim(text) = ''").fetchone()[0] == 0


def test_unknown_forced_provider_is_unavailable(env, monkeypatch):
    monkeypatch.setenv("EFC_LLM_PROVIDER", "olama")
    with pytest.raises(LLMUnavailable):
        generate("triage", "sys", MSG, schema=Label)


def test_bad_cache_row_is_a_miss(env):
    con, fake, _ = env
    fake.script(['{"type":"results"}', '{"type":"fresh"}'])
    generate("triage", "sys", MSG, schema=Label)
    con.execute("update llm_cache set text = '{\"nope\": 1}'")
    assert generate("triage", "sys", MSG, schema=Label).type == "fresh"


def test_dotenv_forces_provider(env, monkeypatch, tmp_path):
    import efc.config as cfg

    _, fake, fake2 = env
    (tmp_path / ".env").write_text("EFC_LLM_PROVIDER=fake2\n")
    monkeypatch.setattr(cfg, "ENV_FILE", tmp_path / ".env")
    fake2.script(['{"type":"results"}'])
    generate("triage", "sys", MSG, schema=Label)
    assert fake2.calls == 1 and fake.calls == 0
