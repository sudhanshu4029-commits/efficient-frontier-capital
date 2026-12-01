"""LLM gateway. All model calls go through generate / generate_text."""

from efc.llm.base import Completion, LLMUnavailable, Provider
from efc.llm.gateway import generate, generate_text

__all__ = ["Completion", "LLMUnavailable", "Provider", "generate", "generate_text"]
