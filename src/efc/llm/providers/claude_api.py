"""Anthropic API with a key. Off unless ANTHROPIC_API_KEY is set."""

import json
import os

from efc.llm.base import Completion, LLMUnavailable


class ClaudeAPIProvider:
    name = "claude_api"

    def complete(self, model, system, messages, json_schema):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise LLMUnavailable("claude_api disabled: no ANTHROPIC_API_KEY", reason="no_api_key")
        import anthropic

        if json_schema is not None:
            system = (f"{system}\n\nReply with ONLY one JSON object matching this JSON schema:\n"
                      f"{json.dumps(json_schema)}")
        try:
            r = anthropic.Anthropic().messages.create(
                model=model, max_tokens=4096,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=messages)
        except anthropic.APIError as e:
            raise LLMUnavailable(f"claude_api: {e}", reason="claude_api_error") from e
        text = "".join(b.text for b in r.content if b.type == "text")
        return Completion(text, r.usage.input_tokens, r.usage.output_tokens, model, self.name)
