"""A deterministic Provider for tests: scripted answers, no network."""

import hashlib
import math
from collections.abc import AsyncIterator

from pydantic import BaseModel, ValidationError

from assembler.models.provider import Completion, Structured, StructuredOutputError, T, Usage


class FakeProvider:
    name = "fake"
    model = "fake-1"

    def __init__(
        self,
        *,
        structured_texts: list[str] | None = None,
        text: str = "hello from fake",
        embed_dim: int = 64,
    ) -> None:
        self.text = text
        self.structured_texts = list(structured_texts or [])
        self.calls: list[tuple[str, str]] = []
        self.embed_dim = embed_dim

    def _usage(self, purpose: str) -> Usage:
        return Usage(
            provider=self.name,
            model=self.model,
            purpose=purpose,
            input_tokens=10,
            output_tokens=5,
            latency_ms=1.0,
            cost_usd=0.0001,
        )

    async def complete(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> Completion:
        self.calls.append(("complete", prompt))
        return Completion(text=self.text, usage=self._usage(purpose))

    async def stream(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> AsyncIterator[str | Usage]:
        self.calls.append(("stream", prompt))
        for word in self.text.split(" "):
            yield word + " "
        yield self._usage(purpose)

    async def structured(
        self, prompt: str, schema: type[T], *, system: str | None = None, purpose: str = ""
    ) -> Structured[T]:
        self.calls.append(("structured", prompt))
        text = self.structured_texts.pop(0) if self.structured_texts else "{}"
        usage = self._usage(purpose)
        try:
            return Structured[schema](value=schema.model_validate_json(text), usage=usage)
        except ValidationError as e:
            raise StructuredOutputError(str(e), text, usage) from e

    def _vector(self, text: str) -> list[float]:
        """A bag-of-words hashed into `embed_dim` buckets: texts sharing words are close."""
        vector = [0.0] * self.embed_dim
        for word in text.lower().split():
            bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % self.embed_dim
            vector[bucket] += 1.0
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        return [x / norm for x in vector]

    async def embed(
        self, texts: list[str], *, purpose: str = ""
    ) -> tuple[list[list[float]], Usage]:
        self.calls.append(("embed", f"{len(texts)} texts"))
        return [self._vector(t) for t in texts], self._usage(purpose)

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        return len(prompt.split())


class Pick(BaseModel):
    color: str
    number: int
