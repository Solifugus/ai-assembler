"""Claude API provider, through the official Anthropic SDK.

Structured output uses the API's constrained decoding (`output_format`) so the text is
schema-valid by construction; the SDK validates it into the Pydantic model. Server-side
fallbacks are on by default so a safety-classifier refusal re-runs on a fallback model
inside the same call.
"""

import time
from collections.abc import AsyncIterator

import anthropic

from assembler import log
from assembler.models import pricing
from assembler.models.provider import (
    Completion,
    RefusedError,
    Structured,
    StructuredOutputError,
    T,
    Usage,
)

logger = log.get(__name__)

BETAS = ["server-side-fallback-2026-07-01"]
MAX_TOKENS = 8000


class ClaudeProvider:
    name = "claude"

    def __init__(
        self,
        model: str = "claude-opus-5-5",
        *,
        effort: str = "medium",
        api_key: str | None = None,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        self.model = model
        self.effort = effort
        self._client = client or anthropic.AsyncAnthropic(api_key=api_key)

    def _usage(self, response: anthropic.types.Message, started: float, purpose: str) -> Usage:
        u = response.usage
        cache_read = u.cache_read_input_tokens or 0
        cache_write = u.cache_creation_input_tokens or 0
        price = pricing.price_for(response.model) or pricing.price_for(self.model)
        cost = (
            pricing.cost_usd(
                price,
                input_tokens=u.input_tokens,
                output_tokens=u.output_tokens,
                cache_read_tokens=cache_read,
                cache_write_tokens=cache_write,
            )
            if price
            else 0.0
        )
        if price is None:
            logger.warning("no price known for model %s; cost recorded as 0", response.model)
        return Usage(
            provider=self.name,
            model=response.model,
            purpose=purpose,
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            latency_ms=(time.perf_counter() - started) * 1000,
            cost_usd=cost,
        )

    def _request(self, prompt: str, system: str | None) -> dict:
        request: dict = {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "messages": [{"role": "user", "content": prompt}],
            "output_config": {"effort": self.effort},
            "betas": BETAS,
            "fallbacks": "default",
        }
        if system:
            request["system"] = system
        return request

    @staticmethod
    def _check_refusal(response: anthropic.types.Message) -> None:
        if response.stop_reason == "refusal":
            details = response.stop_details
            reason = f"{details.category}: {details.explanation}" if details else "no details"
            raise RefusedError(f"model declined the request ({reason})")

    async def complete(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> Completion:
        started = time.perf_counter()
        response = await self._client.beta.messages.create(**self._request(prompt, system))
        self._check_refusal(response)
        text = "".join(b.text for b in response.content if b.type == "text")
        return Completion(text=text, usage=self._usage(response, started, purpose))

    async def stream(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> AsyncIterator[str | Usage]:
        started = time.perf_counter()
        async with self._client.beta.messages.stream(**self._request(prompt, system)) as stream:
            async for text in stream.text_stream:
                yield text
            final = await stream.get_final_message()
        self._check_refusal(final)
        yield self._usage(final, started, purpose)

    async def structured(
        self, prompt: str, schema: type[T], *, system: str | None = None, purpose: str = ""
    ) -> Structured[T]:
        started = time.perf_counter()
        response = await self._client.beta.messages.parse(
            **self._request(prompt, system), output_format=schema
        )
        self._check_refusal(response)
        usage = self._usage(response, started, purpose)
        if response.parsed_output is None:
            text = "".join(b.text for b in response.content if b.type == "text")
            raise StructuredOutputError("response did not parse into the schema", text, usage)
        return Structured[schema](value=response.parsed_output, usage=usage)

    async def embed(
        self, texts: list[str], *, purpose: str = ""
    ) -> tuple[list[list[float]], Usage]:
        from assembler.models.provider import NotSupportedError

        raise NotSupportedError(
            "the Claude API has no embeddings endpoint; use Ollama or a local model"
        )

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        request: dict = {"model": self.model, "messages": [{"role": "user", "content": prompt}]}
        if system:
            request["system"] = system
        result = await self._client.beta.messages.count_tokens(**request)
        return result.input_tokens
