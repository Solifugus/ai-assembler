"""RouterProvider: a Provider named `auto` that chooses between a small and a large model.

A structured call is a cascade: the small model answers first, and the call is
escalated when the draft's own `confidence` is below the threshold or the small model
fails validation. A completion or a stream is routed once, before it starts, on the
prompt's length, because a stream cannot be taken back. When an escalation fails
upstream (unfunded, unreachable, breaker open) the small model's answer stands: a
router that turns a missing frontier model into an error is worse than no router. Every
decision is published as `router.routed` with its reason, and because the wrapped
providers record their own usage, the ledger shows which model actually served. See
docs/design.md §5.1 and §5.3.
"""

from collections.abc import AsyncIterator, Awaitable, Callable

from assembler import log
from assembler.models.provider import (
    Completion,
    NotSupportedError,
    Provider,
    ProviderError,
    Structured,
    StructuredOutputError,
    T,
    Usage,
)

logger = log.get(__name__)

Publish = Callable[..., Awaitable[None]]


class RouterProvider:
    name = "auto"

    def __init__(
        self,
        small: Provider,
        large: Provider,
        *,
        confidence: float = 0.6,
        long_prompt_tokens: int = 3000,
        publish: Publish | None = None,
    ) -> None:
        self.small = small
        self.large = large
        self.confidence = confidence
        self.long_prompt_tokens = long_prompt_tokens
        self._publish = publish

    @property
    def model(self) -> str:
        return f"{self.small.model} -> {self.large.model}"

    async def _routed(self, purpose: str, to: Provider, reason: str) -> None:
        logger.info("routed %s to %s: %s", purpose or "call", to.name, reason)
        if self._publish:
            await self._publish(
                "router.routed", payload={"purpose": purpose, "to": to.name, "reason": reason}
            )

    def route(self, prompt: str, system: str | None, purpose: str) -> tuple[Provider, str]:
        """Where a one-shot call goes: long prompts to the large model, the rest small."""
        chars = len(prompt) + len(system or "")
        tokens = chars // 4  # an estimate is enough for a routing decision
        if tokens > self.long_prompt_tokens:
            return self.large, f"prompt about {tokens} tokens, over {self.long_prompt_tokens}"
        return self.small, f"prompt about {tokens} tokens"

    async def complete(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> Completion:
        chosen, reason = self.route(prompt, system, purpose)
        await self._routed(purpose, chosen, reason)
        return await chosen.complete(prompt, system=system, purpose=purpose)

    async def stream(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> AsyncIterator[str | Usage]:
        chosen, reason = self.route(prompt, system, purpose)
        await self._routed(purpose, chosen, reason)
        async for part in chosen.stream(prompt, system=system, purpose=purpose):
            yield part

    async def structured(
        self, prompt: str, schema: type[T], *, system: str | None = None, purpose: str = ""
    ) -> Structured[T]:
        """Small first; escalate on low confidence or a validation failure."""
        first: Structured[T] | None = None
        try:
            first = await self.small.structured(prompt, schema, system=system, purpose=purpose)
        except StructuredOutputError as e:
            reason = f"{self.small.name} failed validation: {str(e)[:80]}"
        else:
            confidence = getattr(first.value, "confidence", None)
            if not isinstance(confidence, int | float) or confidence >= self.confidence:
                await self._routed(
                    purpose,
                    self.small,
                    "confident" if confidence is not None else "no confidence to judge by",
                )
                return first
            reason = f"{self.small.name} confidence {confidence:.2f} under {self.confidence:.2f}"
        try:
            result = await self.large.structured(prompt, schema, system=system, purpose=purpose)
        except StructuredOutputError:
            raise  # the large model misbehaved; let structured() retry the whole cascade
        except ProviderError:
            if first is None:
                raise
            await self._routed(purpose, self.small, f"{reason}; {self.large.name} unavailable")
            return first
        await self._routed(purpose, self.large, reason)
        return result

    async def embed(
        self, texts: list[str], *, purpose: str = ""
    ) -> tuple[list[list[float]], Usage]:
        try:
            return await self.small.embed(texts, purpose=purpose)
        except NotSupportedError:
            return await self.large.embed(texts, purpose=purpose)

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        return await self.small.count_tokens(prompt, system=system)
