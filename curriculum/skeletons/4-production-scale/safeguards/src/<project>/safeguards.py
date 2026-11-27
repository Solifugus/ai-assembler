"""Timeouts, the circuit breaker, bounded loops, idempotent tools.

Stage 4, task "Timeouts, circuit breakers, iteration limits, idempotency" (lesson 4,
§5 to §8). A timeout bounds one call; a breaker bounds a run of failures: after
`failure_threshold` consecutive failures it opens and rejects every call at once, so a
dead upstream costs nothing per request; after `reset_seconds` it lets one trial call
through (half-open), and success closes it, failure reopens it. Only transport, HTTP
and timeout failures count. A refusal or an invalid structured answer is the model
working, and counting it would open the breaker on a hard question.

To write: `CircuitBreaker` and `with_timeout`; then wrap each provider so every call
passes through both, and prove it with failure injection (a provider that raises, a
provider that sleeps) in tests/test_safeguards.py. Then audit: every loop in the project
has a bound, every creating tool returns the existing thing on a repeat.
"""

import time
from collections.abc import Awaitable
from typing import Literal, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class UpstreamError(Exception):
    """A transport, HTTP or timeout failure, as one type the caller can act on."""


class CircuitOpenError(UpstreamError):
    """The breaker is open: the call was not attempted."""


class BreakerState(BaseModel):
    name: str
    state: Literal["closed", "open", "half_open"]
    failures: int
    last_error: str | None = None


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 5,
        reset_seconds: float = 30.0,
        clock=time.monotonic,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.reset_seconds = reset_seconds
        self._clock = clock

    def allow(self) -> bool:
        """Whether a call may be attempted now. Half-open admits one trial at a time."""
        raise NotImplementedError("stage 4")

    def record_success(self) -> None:
        raise NotImplementedError("stage 4")

    def record_failure(self, error: BaseException) -> None:
        raise NotImplementedError("stage 4")

    def status(self) -> BreakerState:
        raise NotImplementedError("stage 4")


async def with_timeout[T](awaitable: Awaitable[T], seconds: float) -> T:
    """The result, or UpstreamError when `seconds` pass first."""
    raise NotImplementedError("stage 4: asyncio.timeout, re-raised as UpstreamError")
