"""ResilientProvider: a Provider wrapping another with a timeout and a circuit breaker.

Every call is bounded by `timeout_seconds`; a stream is bounded per chunk. Transport,
HTTP and timeout failures, from httpx (Ollama) or the Anthropic SDK, become one
`UpstreamError` and count against the provider's breaker; while it is open calls fail
at once with `CircuitOpenError`. Model behaviour (`StructuredOutputError`,
`RefusedError`, `NotSupportedError`) passes through untouched and counts as a success,
because the upstream answered. See docs/design.md §5.1.
"""

import asyncio
from collections.abc import AsyncIterator

import anthropic
import httpx

from assembler.models.provider import Completion, Provider, ProviderError, Structured, T, Usage
from assembler.observability import Telemetry, set_usage_attributes
from assembler.safeguards import CircuitBreaker, CircuitOpenError, UpstreamError

INFRASTRUCTURE_ERRORS: tuple[type[BaseException], ...] = (
    TimeoutError,
    OSError,
    httpx.HTTPError,
    anthropic.APIConnectionError,
    anthropic.APIStatusError,
)


class ResilientProvider:
    def __init__(
        self,
        inner: Provider,
        breaker: CircuitBreaker,
        timeout_seconds: float,
        telemetry: Telemetry | None = None,
    ) -> None:
        self.inner = inner
        self.breaker = breaker
        self.timeout_seconds = timeout_seconds
        self.telemetry = telemetry or Telemetry(store_size=1)

    @property
    def name(self) -> str:
        return self.inner.name

    @property
    def model(self) -> str:
        return self.inner.model

    def _admit(self) -> None:
        if not self.breaker.allow():
            raise CircuitOpenError(
                f"provider {self.name} is unavailable (breaker open after "
                f"{self.breaker.status().failures} failures: {self.breaker.status().last_error})"
            )

    def _failed(self, error: BaseException) -> UpstreamError:
        self.breaker.record_failure(error)
        if isinstance(error, TimeoutError):
            return UpstreamError(f"{self.name} timed out after {self.timeout_seconds:g}s")
        return UpstreamError(f"{self.name}: {type(error).__name__}: {error}")

    async def _call(self, operation: str, purpose: str, make_call, usage_of=None):
        """`make_call` builds the coroutine only once the breaker has admitted the call.

        The call runs inside a `model.<operation>` span; `usage_of` extracts the Usage
        from the result so the span carries tokens and cost."""
        with self.telemetry.span(
            f"model.{operation}", provider=self.name, model=self.model, purpose=purpose
        ) as span:
            self._admit()
            try:
                async with asyncio.timeout(self.timeout_seconds):
                    result = await make_call()
            except INFRASTRUCTURE_ERRORS as e:
                raise self._failed(e) from e
            except ProviderError as e:
                self.breaker.record_success()  # the model answered; what it said is not our concern
                if (usage := getattr(e, "usage", None)) is not None:
                    set_usage_attributes(span, usage)
                raise
            self.breaker.record_success()
            if usage_of is not None:
                set_usage_attributes(span, usage_of(result))
            return result

    async def complete(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> Completion:
        return await self._call(
            "complete",
            purpose,
            lambda: self.inner.complete(prompt, system=system, purpose=purpose),
            lambda r: r.usage,
        )

    async def structured(
        self, prompt: str, schema: type[T], *, system: str | None = None, purpose: str = ""
    ) -> Structured[T]:
        return await self._call(
            "structured",
            purpose,
            lambda: self.inner.structured(prompt, schema, system=system, purpose=purpose),
            lambda r: r.usage,
        )

    async def embed(
        self, texts: list[str], *, purpose: str = ""
    ) -> tuple[list[list[float]], Usage]:
        return await self._call(
            "embed", purpose, lambda: self.inner.embed(texts, purpose=purpose), lambda r: r[1]
        )

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        return await self._call(
            "count_tokens", "", lambda: self.inner.count_tokens(prompt, system=system)
        )

    async def stream(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> AsyncIterator[str | Usage]:
        with self.telemetry.span(
            "model.stream", provider=self.name, model=self.model, purpose=purpose
        ) as span:
            self._admit()
            source = self.inner.stream(prompt, system=system, purpose=purpose)
            try:
                while True:
                    try:
                        async with asyncio.timeout(self.timeout_seconds):
                            part = await anext(source)
                    except StopAsyncIteration:
                        break
                    if isinstance(part, Usage):
                        set_usage_attributes(span, part)
                    yield part
            except INFRASTRUCTURE_ERRORS as e:
                raise self._failed(e) from e
            except ProviderError:
                self.breaker.record_success()
                raise
            self.breaker.record_success()
