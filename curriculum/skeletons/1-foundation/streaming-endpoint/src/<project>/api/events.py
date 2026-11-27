"""An in-process event bus and the server-sent events route that delivers it.

Stage 1, task "Add a server-sent events endpoint" (lesson 1, §3). Every component
publishes `Event`s here; a browser holds one SSE connection and renders whatever
arrives. SSE rather than WebSockets because it is plain HTTP: it passes proxies, the
browser's EventSource reconnects by itself, and nothing here needs the client to stream.

To write:
- `EventBus.publish` delivers an event to every subscriber's queue without blocking the
  publisher; `subscribe` returns a new queue; `unsubscribe` forgets it (always, also
  when the client disconnects mid-stream).
- A route `GET /api/events` (register it in app.py) that sends a `hello` event first,
  so a client knows it is connected, then every published event as
  `event: <type>` / `data: <json>` lines (sse-starlette's EventSourceResponse does the
  framing). Accept `?limit=` so a test or a curl can ask for a bounded stream.
- Verify reconnection by hand: `curl -N localhost:8000/api/events`, restart the server,
  watch the browser's EventSource reconnect.

The tests in tests/test_events.py pass when this is done.
"""

import asyncio
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


class Event(BaseModel):
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    time: datetime = Field(default_factory=lambda: datetime.now(UTC))


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[Event]] = set()

    async def publish(self, event: Event) -> None:
        raise NotImplementedError("stage 1: deliver to every subscriber without blocking")

    def subscribe(self) -> asyncio.Queue[Event]:
        raise NotImplementedError("stage 1: a new queue per subscriber")

    def unsubscribe(self, queue: asyncio.Queue[Event]) -> None:
        raise NotImplementedError("stage 1: forget the queue; call this on disconnect too")

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)
