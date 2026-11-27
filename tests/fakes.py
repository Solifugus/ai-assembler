"""A deterministic Provider for tests: scripted answers, no network."""

from collections.abc import AsyncIterator

from pydantic import BaseModel, ValidationError

from assembler.models.provider import Completion, Structured, StructuredOutputError, T, Usage


class FakeProvider:
    name = "fake"
    model = "fake-1"

    def __init__(
        self, *, structured_texts: list[str] | None = None, text: str = "hello from fake"
    ) -> None:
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

    async def embed(
        self, texts: list[str], *, purpose: str = ""
    ) -> tuple[list[list[float]], Usage]:
        return [[0.0, 1.0] for _ in texts], self._usage(purpose)

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        return len(prompt.split())


class Pick(BaseModel):
    color: str
    number: int
