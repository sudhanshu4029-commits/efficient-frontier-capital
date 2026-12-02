"""Claude via the Agent SDK, signed in with the Claude Pro plan (no API key)."""

import asyncio
import json
import os

from efc.llm.base import Completion, LLMUnavailable

REASON = "claude_login_or_limit"


def _prompt(messages: list[dict], json_schema: dict | None) -> str:
    parts = [f"{m['role'].upper()}: {m['content']}" for m in messages]
    if json_schema is not None:
        parts.append("Reply with ONLY one JSON object matching this JSON schema, no prose, "
                     f"no code fences:\n{json.dumps(json_schema)}")
    return "\n\n".join(parts)


class ClaudeSDKProvider:
    name = "claude_sdk"

    def __init__(self, query_fn=None, timeout: float = 150):
        self._query, self.timeout = query_fn, timeout

    def complete(self, model, system, messages, json_schema):
        try:
            call = self._complete(model, system, messages, json_schema)
            return asyncio.run(asyncio.wait_for(call, self.timeout))
        except TimeoutError as e:
            raise LLMUnavailable("claude_sdk: no answer in time", reason="claude_timeout") from e
        except LLMUnavailable:
            raise
        except Exception as e:  # login expired, plan limit, CLI missing, process error
            raise LLMUnavailable(f"claude_sdk: {e}", reason=REASON) from e

    async def _complete(self, model, system, messages, json_schema):
        from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, TextBlock

        query = self._query
        if query is None:
            from claude_agent_sdk import query
        env = {"ANTHROPIC_API_KEY": ""} if not os.environ.get("EFC_ALLOW_API_KEY") else {}
        options = ClaudeAgentOptions(system_prompt=system, model=model, max_turns=1, tools=[],
                                     setting_sources=[], env=env)
        texts: list[str] = []
        result = None
        async for msg in query(prompt=_prompt(messages, json_schema), options=options):
            if isinstance(msg, AssistantMessage):
                texts += [b.text for b in msg.content if isinstance(b, TextBlock)]
            elif isinstance(msg, ResultMessage):
                result = msg
        if result is None or result.is_error:
            detail = result.result if result else "no result"
            raise LLMUnavailable(f"claude_sdk error: {detail}", reason=REASON)
        u = result.usage or {}
        text = result.result if result.result is not None else "".join(texts)
        # Most of a prompt is reported as cache writes or reads; all of it counts.
        kinds = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        read = sum(int(u.get(k) or 0) for k in kinds)
        return Completion(text, read, int(u.get("output_tokens", 0)),
                          model, self.name)
