"""Ollama over HTTP (/api/chat with a JSON-schema `format`)."""

import httpx

from efc.llm.base import Completion, LLMUnavailable


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, client: httpx.Client | None = None, timeout: float = 240):
        self.base_url, self.timeout = base_url.rstrip("/"), timeout
        self.client = client or httpx.Client(timeout=timeout)

    def complete(self, model, system, messages, json_schema):
        body = {"model": model, "stream": False, "think": False,
                "messages": [{"role": "system", "content": system}, *messages],
                "options": {"temperature": 0}}
        if json_schema is not None:
            body["format"] = json_schema
        try:
            r = self.client.post(f"{self.base_url}/api/chat", json=body)
            r.raise_for_status()
        except (httpx.HTTPError, OSError) as e:
            raise LLMUnavailable(f"ollama: {e}", reason="ollama_down") from e
        try:
            d = r.json()
            text = d["message"]["content"]
        except (ValueError, KeyError, TypeError) as e:
            raise LLMUnavailable(f"ollama: bad response body: {e}", reason="ollama_bad_body") from e
        return Completion(text, d.get("prompt_eval_count", 0), d.get("eval_count", 0), model,
                          self.name)
