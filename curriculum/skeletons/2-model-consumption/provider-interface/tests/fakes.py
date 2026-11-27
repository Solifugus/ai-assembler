"""A deterministic Provider for tests: scripted answers, no network. Test infrastructure,
given whole; the real providers are the task."""

import hashlib
import math
from collections.abc import AsyncIterator

from pydantic import BaseModel, ValidationError

from <project>.models.provider import Completion, Structured, StructuredOutputError, T, Usage


class FakeProvider:
    name = "fake"
    model = "fake-1"

    def __init__(self, *, structured_texts: list[str] | None = None, text: str = "fake") -> None:
        self.text = text
        self.structured_texts = list(structured_texts or [])
        self.calls: list[tuple[str, str]] = []

    def _usage(self, purpose: str) -> Usage:
        return Usage(
            provider=self.name,
            model=self.model,
            purpose=purpose,
            input_tokens=10,
            output_tokens=5,
            latency_ms=1.0,
            cost_usd=0.0,
        )

    async def complete(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> Completion:
        self.calls.append(("complete", purpose))
        return Completion(text=self.text, usage=self._usage(purpose))

    async def stream(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> AsyncIterator[str | Usage]:
        self.calls.append(("stream", purpose))
        for word in self.text.split(" "):
            yield word + " "
        yield self._usage(purpose)

    async def structured(
        self, prompt: str, schema: type[T], *, system: str | None = None, purpose: str = ""
    ) -> Structured[T]:
        self.calls.append(("structured", purpose))
        text = self.structured_texts.pop(0) if self.structured_texts else "{}"
        usage = self._usage(purpose)
        try:
            return Structured(value=schema.model_validate_json(text), usage=usage)
        except ValidationError as e:
            raise StructuredOutputError(str(e), text=text, usage=usage) from e

    async def embed(
        self, texts: list[str], *, purpose: str = ""
    ) -> tuple[list[list[float]], Usage]:
        self.calls.append(("embed", purpose))
        return [self._vector(t) for t in texts], self._usage(purpose)

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        return len(prompt.split())

    @staticmethod
    def _vector(text: str, dim: int = 64) -> list[float]:
        digest = hashlib.sha256(text.encode()).digest()
        raw = [(digest[i % len(digest)] - 128) / 128 for i in range(dim)]
        norm = math.sqrt(sum(x * x for x in raw)) or 1.0
        return [x / norm for x in raw]


class Answer(BaseModel):
    """A small schema the structured tests use."""

    color: str
    number: int
