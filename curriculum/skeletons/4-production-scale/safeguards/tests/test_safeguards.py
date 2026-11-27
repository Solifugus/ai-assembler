"""Stage 4: the breaker opens, half-opens and closes; the timeout bounds a call."""

import asyncio

import pytest

from <project>.safeguards import CircuitBreaker, UpstreamError, with_timeout


def test_breaker_opens_half_opens_and_closes():
    now = [0.0]
    b = CircuitBreaker("x", failure_threshold=2, reset_seconds=10, clock=lambda: now[0])
    assert b.allow() and b.status().state == "closed"
    b.record_failure(OSError("down"))
    assert b.allow(), "one failure is not a run"
    b.record_failure(OSError("down"))
    assert b.status().state == "open" and not b.allow()
    now[0] += 10
    assert b.status().state == "half_open"
    assert b.allow() and not b.allow(), "exactly one trial at a time"
    b.record_failure(OSError("still down"))
    assert b.status().state == "open"
    now[0] += 10
    assert b.allow()
    b.record_success()
    assert b.status().state == "closed" and b.status().failures == 0


async def test_timeout_becomes_an_upstream_error():
    with pytest.raises(UpstreamError):
        await with_timeout(asyncio.sleep(1), seconds=0.01)
    assert await with_timeout(asyncio.sleep(0, result=7), seconds=1) == 7
