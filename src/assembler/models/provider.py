"""The Provider protocol: the one interface every model call uses.

Implementations (Claude API, Ollama, later vLLM) arrive with iteration 1. The protocol
is fixed now so the tutor, the evals and the router are written against it rather than
against any one vendor's SDK. See docs/design.md §5.2.
"""

from collections.abc import AsyncIterator
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class Usage(BaseModel):
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cost_usd: float


class Completion(BaseModel):
    text: str
    usage: Usage


class Provider(Protocol):
    name: str

    async def complete(self, prompt: str, *, system: str | None = None) -> Completion: ...

    def stream(self, prompt: str, *, system: str | None = None) -> AsyncIterator[str]: ...

    async def structured(self, prompt: str, schema: type[T], *, system: str | None = None) -> T: ...

    async def embed(self, texts: list[str]) -> list[list[float]]: ...
