"""Safeguards: the circuit breaker and the errors every outbound failure becomes.

A timeout bounds one call; a circuit breaker bounds a run of failures. After
`failure_threshold` consecutive failures the breaker opens and rejects every call at
once, so a dead upstream costs nothing per request. After `reset_seconds` it lets one
trial call through (half-open): success closes it, failure reopens it. Model behaviour
(a refusal, an invalid structured answer) is a success for the breaker's purposes; only
transport, HTTP and timeout failures count. See docs/design.md §5.1 and §7.
"""

import time
from typing import Literal

from pydantic import BaseModel

from assembler import log
from assembler.models.provider import ProviderError

logger = log.get(__name__)


class UpstreamError(ProviderError):
    """A transport, HTTP or timeout failure of a provider, as one type the caller can act on."""


class CircuitOpenError(UpstreamError):
    """The breaker is open: the call was not attempted."""


class BreakerState(BaseModel):
    name: str
    state: Literal["closed", "open", "half_open"]
    failures: int
    opened_at: float | None = None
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
        self._failures = 0
        self._opened_at: float | None = None
        self._trial_in_flight = False
        self._last_error: str | None = None

    def _state(self) -> Literal["closed", "open", "half_open"]:
        if self._opened_at is None:
            return "closed"
        if self._clock() - self._opened_at >= self.reset_seconds:
            return "half_open"
        return "open"

    def allow(self) -> bool:
        """Whether a call may be attempted now. Half-open admits one trial at a time."""
        match self._state():
            case "closed":
                return True
            case "open":
                return False
            case _:
                if self._trial_in_flight:
                    return False
                self._trial_in_flight = True
                return True

    def record_success(self) -> None:
        if self._opened_at is not None:
            logger.info("breaker %s closed after a successful trial", self.name)
        self._failures = 0
        self._opened_at = None
        self._trial_in_flight = False
        self._last_error = None

    def record_failure(self, error: BaseException) -> None:
        self._failures += 1
        self._last_error = f"{type(error).__name__}: {error}"[:200]
        self._trial_in_flight = False
        if self._opened_at is not None or self._failures >= self.failure_threshold:
            if self._opened_at is None:
                logger.error(
                    "breaker %s opened after %d failures: %s",
                    self.name,
                    self._failures,
                    self._last_error,
                )
            self._opened_at = self._clock()

    def status(self) -> BreakerState:
        return BreakerState(
            name=self.name,
            state=self._state(),
            failures=self._failures,
            opened_at=self._opened_at,
            last_error=self._last_error,
        )
