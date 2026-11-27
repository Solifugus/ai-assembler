"""Stage 1: the bus delivers, and the SSE route streams it."""

from <project>.api.events import Event, EventBus


async def test_bus_delivers_to_every_subscriber_and_forgets_on_unsubscribe():
    bus = EventBus()
    a, b = bus.subscribe(), bus.subscribe()
    await bus.publish(Event(type="hello"))
    assert (await a.get()).type == "hello"
    assert (await b.get()).type == "hello"
    bus.unsubscribe(a)
    assert bus.subscriber_count == 1


def test_events_route_streams_server_sent_events(client):
    """The route must send a `hello` event on connect, or this test waits forever: a
    client that cannot tell it is connected cannot tell it was disconnected either."""
    with client.stream("GET", "/api/events?limit=1") as stream:
        assert stream.headers["content-type"].startswith("text/event-stream")
        lines = stream.iter_lines()
        first = next(line for line in lines if line.startswith("event:"))
    assert first == "event: hello"
