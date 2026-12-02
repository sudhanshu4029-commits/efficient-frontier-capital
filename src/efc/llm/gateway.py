"""The only code that talks to a model. Tiers map to provider:model in config/llm.yaml."""

import json
import logging
import os
import re
import time
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from efc.config import CONFIG_DIR, get_settings
from efc.llm import cache, usage
from efc.llm.base import LLMUnavailable, Provider

log = logging.getLogger(__name__)
_state: dict[str, Any] = {"con": None, "config": None, "providers": {}, "last": {}}


def configure(con=None, config: dict | None = None, providers: dict | None = None,
              reset: bool = False) -> None:
    """Inject a connection, config or providers (tests, CLI). reset=True clears all."""
    if reset:
        _state.update(con=None, config=None, providers={})
        return
    if con is not None:
        _state["con"] = con
    if config is not None:
        _state["config"] = config
    if providers is not None:
        _state["providers"].update(providers)


def last_used() -> dict:
    """provider, model_id and prompt_version behind the most recent answer (cached or not)."""
    return dict(_state["last"])


def settings() -> dict:
    """The contents of config/llm.yaml in force."""
    return _config()


def has_connection() -> bool:
    return _state["con"] is not None


def _config() -> dict:
    if _state["config"] is None:
        _state["config"] = yaml.safe_load((CONFIG_DIR / "llm.yaml").read_text(encoding="utf-8"))
    return _state["config"]


def _con():
    if _state["con"] is None:
        from efc.db import connect
        _state["con"] = connect()
    return _state["con"]


def _provider(name: str) -> Provider:
    if name not in _state["providers"]:
        from efc.llm.providers import build
        _state["providers"][name] = build(name)
    return _state["providers"][name]


def _route(tier: str) -> tuple[list[tuple[str, str]], int]:
    cfg = _config()
    t = cfg["tiers"][tier]
    forced = os.environ.get("EFC_LLM_PROVIDER") or get_settings().llm_provider
    if forced:
        if forced not in cfg["providers"]:
            raise LLMUnavailable(f"EFC_LLM_PROVIDER={forced!r} is not a configured provider",
                                 reason="unknown_provider")
        return [(forced, cfg["providers"][forced]["default_model"])], t.get("max_retries", 2)
    chain = [(t["provider"], t["model"])]
    for fb in t.get("fallback", []):
        p, m = fb.split(":", 1)
        chain.append((p, m))
    return chain, t.get("max_retries", 2)


def _strip_fences(text: str) -> str:
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip()


def _run(tier: str, system: str, messages: list[dict], schema: type[BaseModel] | None,
         use_cache: bool = True):
    con, pv = _con(), _config().get("prompt_version", "v1")
    json_schema = schema.model_json_schema() if schema else None
    chain, max_retries = _route(tier)
    errors: list[str] = []
    for pname, model in chain:
        _state["last"] = {"provider": pname, "model_id": model, "prompt_version": pv}
        key = cache.cache_key(pname, model, system, messages, json_schema, pv)
        hit = cache.get(con, key) if use_cache else None
        if hit is not None and hit.strip():
            try:
                return schema.model_validate_json(hit) if schema else hit
            except ValidationError:
                log.warning("stale cache row ignored for tier %s", tier)
        msgs = list(messages)
        for _attempt in range(max_retries + 1):
            t0 = time.perf_counter()
            try:
                comp = _provider(pname).complete(model, system, msgs, json_schema)
            except LLMUnavailable as e:
                usage.record(con, tier, pname, model, 0, 0, _ms(t0), False, e.reason)
                errors.append(f"{pname}:{e.reason}")
                break
            usage.record(con, tier, pname, model, comp.input_tokens, comp.output_tokens,
                         _ms(t0), True)
            if not comp.text.strip():
                errors.append(f"{pname}:empty_reply")
                continue
            if schema is None:
                cache.put(con, key, pname, model, comp.text, comp.input_tokens,
                          comp.output_tokens)
                return comp.text
            body = _strip_fences(comp.text)
            try:
                obj = schema.model_validate_json(body)
            except ValidationError as e:
                errors.append(f"{pname}:invalid_json")
                msgs = msgs + [
                    {"role": "assistant", "content": comp.text},
                    {"role": "user", "content": "That was not valid JSON for the schema. "
                     f"Error: {str(e)[:500]}. Reply with only the JSON object."},
                ]
                continue
            cache.put(con, key, pname, model, obj.model_dump_json(), comp.input_tokens,
                      comp.output_tokens)
            return obj
    log.warning("LLM tier %s unavailable: %s", tier, errors)
    raise LLMUnavailable(f"tier {tier} failed: {json.dumps(errors)}",
                         reason=errors[-1] if errors else "unavailable")


def _ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000


def generate(tier: str, system: str, messages: list[dict], schema: type[BaseModel],
             use_cache: bool = True) -> BaseModel:
    return _run(tier, system, messages, schema, use_cache)


def generate_text(tier: str, system: str, messages: list[dict]) -> str:
    return _run(tier, system, messages, None)
