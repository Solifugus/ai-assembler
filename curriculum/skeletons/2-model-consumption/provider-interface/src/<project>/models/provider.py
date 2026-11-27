"""The Provider protocol: the one interface every model call goes through.

Stage 2, task "Put every model call behind one Provider protocol" (lesson 2, §1 and §2).
Two implementations sit behind it, the Claude API (claude.py) and Ollama (ollama.py),
and nothing outside this package imports a vendor SDK. Every result carries a `Usage`:
model, tokens in and out, latency and the cost computed from pricing.py, so cost is a
number the ledger adds up rather than a guess at the end of the month.

The protocol and the result types are given; the implementations are the task. Tag
every call with a `purpose` ("extract.fields", "judge.requirement") so usage can be
grouped by what the call was for, not only by model.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Protocol, TypeVar, runtime_checkable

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
    latency_ms: float
    cost_usd: float
    time: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens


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


class NotSupportedError(ProviderError):
    """This provider cannot perform the operation (the Claude API has no embeddings)."""


@runtime_checkable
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
    ) -> tuple[list[list[float]], Usage]:
        """One vector per text."""
        ...

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        """Tokens the prompt would consume on this model. Exact where the provider can say."""
        ...
