import json

import httpx
import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from efc.llm.base import LLMUnavailable
from efc.llm.providers.claude_api import ClaudeAPIProvider
from efc.llm.providers.claude_sdk import ClaudeSDKProvider
from efc.llm.providers.ollama import OllamaProvider

MSG = [{"role": "user", "content": "2+3?"}]
SCHEMA = {"type": "object", "properties": {"answer": {"type": "integer"}}}


def test_ollama_connection_refused():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    p = OllamaProvider("http://ollama:11434", client=client)
    with pytest.raises(LLMUnavailable) as e:
        p.complete("qwen3:4b", "sys", MSG, SCHEMA)
    assert e.value.reason == "ollama_down"


def test_ollama_returns_completion():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": '{"answer": 5}'},
                                         "prompt_eval_count": 12, "eval_count": 4})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    p = OllamaProvider("http://ollama:11434", client=client)
    c = p.complete("qwen3:4b", "sys", MSG, SCHEMA)
    assert c.text == '{"answer": 5}' and c.input_tokens == 12 and c.output_tokens == 4
    assert seen["format"] == SCHEMA and seen["stream"] is False
    assert seen["messages"][0] == {"role": "system", "content": "sys"}


def _result(is_error=False, text='{"answer": 5}'):
    return ResultMessage(subtype="error" if is_error else "success", duration_ms=1,
                         duration_api_ms=1, is_error=is_error, num_turns=1, session_id="s",
                         usage={"input_tokens": 20, "output_tokens": 3}, result=text)


def test_sdk_auth_error_unavailable():
    async def query_fn(prompt, options):
        raise RuntimeError("Invalid API key · Please run /login")
        yield  # pragma: no cover

    with pytest.raises(LLMUnavailable) as e:
        ClaudeSDKProvider(query_fn=query_fn).complete("m", "sys", MSG, SCHEMA)
    assert e.value.reason == "claude_login_or_limit"


def test_sdk_error_result_unavailable():
    async def query_fn(prompt, options):
        yield _result(is_error=True, text="usage limit reached")

    with pytest.raises(LLMUnavailable) as e:
        ClaudeSDKProvider(query_fn=query_fn).complete("m", "sys", MSG, SCHEMA)
    assert e.value.reason == "claude_login_or_limit"


def test_sdk_success():
    async def query_fn(prompt, options):
        yield AssistantMessage(content=[TextBlock(text='{"answer": 5}')], model="m")
        yield _result()

    c = ClaudeSDKProvider(query_fn=query_fn).complete("m", "sys", MSG, SCHEMA)
    assert c.text == '{"answer": 5}' and c.input_tokens == 20 and c.provider == "claude_sdk"


def test_api_disabled_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(LLMUnavailable) as e:
        ClaudeAPIProvider().complete("m", "sys", MSG, SCHEMA)
    assert e.value.reason == "no_api_key"


def test_smoke_cli_uses_forced_provider_without_cache(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from efc.cli import app
    from efc.db import connect
    from efc.llm.gateway import configure
    from efc.llm.providers.fake import FakeProvider

    fake = FakeProvider("fake")
    fake.script(['{"answer": 5}', '{"answer": 5}'])
    cfg = {"prompt_version": "t", "tiers": {"triage": {"provider": "x", "model": "x"}},
           "providers": {"fake": {"default_model": "f"}}}
    configure(con=connect(tmp_path / "t.duckdb"), config=cfg, providers={"fake": fake})
    try:
        for _ in range(2):
            out = CliRunner().invoke(app, ["llm", "smoke", "--provider", "fake"])
            assert out.exit_code == 0, out.output
            assert "answer=5" in out.output
        assert fake.calls == 2
    finally:
        configure(reset=True)
        monkeypatch.delenv("EFC_LLM_PROVIDER", raising=False)


def test_ollama_bad_body_unavailable():
    bad = httpx.MockTransport(lambda r: httpx.Response(200, text="<html>"))
    client = httpx.Client(transport=bad)
    with pytest.raises(LLMUnavailable):
        OllamaProvider("http://ollama:11434", client=client).complete("m", "s", MSG, SCHEMA)


def test_claude_call_has_a_time_limit():
    import asyncio

    async def query_fn(prompt, options):
        await asyncio.sleep(30)
        yield _result()

    with pytest.raises(LLMUnavailable) as e:
        ClaudeSDKProvider(query_fn=query_fn, timeout=0.2).complete("m", "s", MSG, None)
    assert e.value.reason == "claude_timeout"


def test_model_timeouts_are_shorter_than_the_lock_wait():
    from inspect import signature

    from efc.db import write_lock

    wait = signature(write_lock).parameters["wait_s"].default
    assert OllamaProvider("http://x").timeout < wait / 2 and ClaudeSDKProvider().timeout < wait / 2


def test_claude_usage_counts_cached_prompt_tokens():
    async def query_fn(prompt, options):
        r = _result()
        r.usage = {"input_tokens": 2, "cache_creation_input_tokens": 857, "cache_read_input_tokens": 100, "output_tokens": 4}
        yield r

    c = ClaudeSDKProvider(query_fn=query_fn).complete("m", "s", MSG, None)
    assert (c.input_tokens, c.output_tokens) == (959, 4)


def test_every_desk_runs_on_claude_and_never_falls_back_to_the_local_model():
    import yaml

    from efc.config import CONFIG_DIR

    tiers = yaml.safe_load((CONFIG_DIR / "llm.yaml").read_text(encoding="utf-8"))["tiers"]
    for t in tiers.values():
        assert t["provider"] == "claude_sdk" and all(f.startswith("claude_sdk:") for f in t["fallback"])
