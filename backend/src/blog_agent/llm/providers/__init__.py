"""Provider adapters."""

from blog_agent.llm.registry import ModelEntry
from blog_agent.llm.types import ProviderAdapter


def make_adapter(entry: ModelEntry) -> ProviderAdapter:
    """Build the adapter for a registry entry. Imports are lazy so unused SDKs are not loaded."""
    if entry.provider == "openai_compatible":
        from blog_agent.llm.providers.openai_compatible import OpenAICompatibleAdapter

        return OpenAICompatibleAdapter(entry)
    if entry.provider == "anthropic":
        from blog_agent.llm.providers.anthropic import AnthropicAdapter

        return AnthropicAdapter(entry)
    raise ValueError(f"unknown provider: {entry.provider}")
