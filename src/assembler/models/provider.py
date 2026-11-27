"""The Provider protocol: the one interface every model call uses.

Two implementations, the Claude API and Ollama, sit behind it. The tutor, the evals
and the router are written against this protocol rather than against a vendor SDK,
so a model swap is a configuration change. See docs/design.md §5.2.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Protocol, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T", bound=BaseModel)


class Usage(BaseModel):
    """What one model call consumed. Every call records one of these."""

    provider: str
    model: str
    purpose: str = ""
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    latency_ms: float
    cost_usd: float
    time: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )


class Completion(BaseModel):
    text: str
    usage: Usage


class Structured[T: BaseModel](BaseModel):
    value: T
    usage: Usage
    attempts: int = 1


class ProviderError(Exception):
    """Base class for provider failures the caller can act on."""


class StructuredOutputError(ProviderError):
    """The model returned text that does not satisfy the schema."""

    def __init__(self, message: str, text: str = "", usage: Usage | None = None) -> None:
        super().__init__(message)
        self.text = text
        self.usage = usage


class RefusedError(ProviderError):
    """The provider declined the request (stop_reason refusal)."""


class NotSupportedError(ProviderError):
    """This provider cannot perform the operation (e.g. Claude has no embeddings)."""


class Provider(Protocol):
    name: str
    model: str

    async def complete(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> Completion:
        """One prompt in, one text out, with usage."""
        ...

    def stream(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> AsyncIterator[str | Usage]:
        """Yields text deltas as they arrive, then a final Usage."""
        ...

    async def structured(
        self, prompt: str, schema: type[T], *, system: str | None = None, purpose: str = ""
    ) -> Structured[T]:
        """Constrained decoding into `schema`, validated. One attempt; structured.py retries."""
        ...

    async def embed(
        self, texts: list[str], *, purpose: str = ""
    ) -> tuple[list[list[float]], Usage]: ...

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        """Tokens the prompt would consume on this model. Exact where the provider can say."""
        ...
