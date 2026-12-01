"""Provider protocol shared by every LLM backend."""

from dataclasses import dataclass
from typing import Protocol


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    provider: str


class LLMUnavailable(Exception):
    """No provider could produce a valid answer. Callers continue without AI."""

    def __init__(self, message: str, reason: str = "unavailable"):
        super().__init__(message)
        self.reason = reason


class Provider(Protocol):
    name: str

    def complete(self, model: str, system: str, messages: list[dict],
                 json_schema: dict | None) -> Completion: ...
