"""Scripted provider for tests. Never calls a network."""

from efc.llm.base import Completion, LLMUnavailable


class FakeProvider:
    def __init__(self, name: str = "fake"):
        self.name = name
        self.calls = 0
        self.last_messages: list[dict] = []
        self._script: list[str] = []
        self._unavailable = False

    def script(self, responses: list[str]) -> None:
        self._script = list(responses)

    def raise_unavailable(self) -> None:
        self._unavailable = True

    def complete(self, model, system, messages, json_schema):
        self.calls += 1
        self.last_messages = messages
        if self._unavailable or not self._script:
            raise LLMUnavailable(f"{self.name} unavailable", reason="fake_unavailable")
        text = self._script.pop(0)
        return Completion(text, len(system) + 10, len(text), model, self.name)
