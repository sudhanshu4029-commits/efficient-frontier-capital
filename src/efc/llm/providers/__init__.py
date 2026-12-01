"""Provider factory."""


def build(name: str):
    if name == "ollama":
        from efc.config import get_settings
        from efc.llm.providers.ollama import OllamaProvider
        return OllamaProvider(base_url=get_settings().ollama_url)
    if name == "claude_sdk":
        from efc.llm.providers.claude_sdk import ClaudeSDKProvider
        return ClaudeSDKProvider()
    if name == "claude_api":
        from efc.llm.providers.claude_api import ClaudeAPIProvider
        return ClaudeAPIProvider()
    raise KeyError(f"unknown provider {name}")
