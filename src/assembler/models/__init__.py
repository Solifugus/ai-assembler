"""Model providers. Every model call in the system goes through `Provider`."""

from assembler.models.provider import (
    Completion,
    NotSupportedError,
    Provider,
    ProviderError,
    RefusedError,
    Structured,
    StructuredOutputError,
    Usage,
)
from assembler.settings import Settings


def build_providers(settings: Settings) -> dict[str, Provider]:
    """The providers this installation offers, keyed by name."""
    from assembler.models.claude import ClaudeProvider
    from assembler.models.ollama import OllamaProvider

    return {
        "claude": ClaudeProvider(
            settings.claude_model, effort=settings.claude_effort, api_key=settings.anthropic_api_key
        ),
        "ollama": OllamaProvider(
            settings.ollama_model,
            base_url=settings.ollama_url,
            embed_model=settings.ollama_embed_model,
            num_ctx=settings.ollama_num_ctx,
            num_predict=settings.ollama_num_predict,
        ),
    }


__all__ = [
    "Completion",
    "NotSupportedError",
    "Provider",
    "ProviderError",
    "RefusedError",
    "Structured",
    "StructuredOutputError",
    "Usage",
    "build_providers",
]
