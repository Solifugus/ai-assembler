"""Traces: spans nest into trees, errors are marked, the service exposes them and the budgets."""

import pytest

from assembler.observability import Telemetry, _parse_headers


def test_spans_nest_into_a_trace_tree_and_errors_are_marked():
    t = Telemetry(store_size=5)
    with t.span("outer", stage="1"):
        with t.span("inner.a"):
            pass
        with pytest.raises(ValueError), t.span("inner.b"):
            raise ValueError("boom")
    assert t.traces() == [] or t.traces()[0].name == "outer"
    traces = t.traces()
    assert len(traces) == 1
    trace = traces[0]
    assert trace.spans == 3 and trace.root.attributes == {"stage": "1"}
    names = [c.name for c in trace.root.children]
    assert names == ["inner.a", "inner.b"]
    failed = trace.root.children[1]
    assert failed.status == "error" and failed.error == "boom"
    assert trace.root.status == "ok"
    # The store is a ring: old traces fall off.
    for i in range(6):
        with t.span(f"t{i}"):
            pass
    assert len(t.traces(limit=50)) == 5
    t.close()


def test_headers_parse_and_endpoint_is_completed():
    assert _parse_headers("Authorization=Basic abc, X-Y=1") == {
        "Authorization": "Basic abc",
        "X-Y": "1",
    }
    assert _parse_headers(None) == {}
    t = Telemetry(store_size=1, otlp_endpoint="http://localhost:4318")
    assert t.exporting_to == "http://localhost:4318/v1/traces"
    t.close()


def test_tutor_ask_leaves_a_trace_and_feeds_the_operations_report(client, fake):
    r = client.post(
        "/api/tutor/ask", json={"stage": "1-foundation", "question": "SSE or WebSockets?"}
    )
    assert r.status_code == 200
    traces = client.get("/api/traces?limit=5").json()
    ask = next(t for t in traces if t["name"] == "tutor.ask")
    assert ask["root"]["attributes"]["stage"] == "1-foundation"
    assert ask["root"]["attributes"]["cached"] == "no"
    children = {c["name"] for c in ask["root"]["children"]}
    assert "cache.exact" in children and "retrieval.search" in children
    model_spans = [c for c in _walk(ask["root"]) if c["name"].startswith("model.")]
    assert model_spans and all("gen_ai.usage.input_tokens" in s["attributes"] for s in model_spans)
    assert {s["attributes"]["purpose"] for s in model_spans} >= {"tutor.ask", "retrieval.query"}

    # The same question again is a cache hit: cheaper, and the report says so.
    client.post("/api/tutor/ask", json={"stage": "1-foundation", "question": "SSE or WebSockets?"})
    ops = client.get("/api/operations").json()
    assert ops["questions"] == 2 and ops["cached"] == 1 and ops["failed"] == 0
    assert ops["availability"] == 1.0
    assert ops["latency"]["tutor.ask"]["count"] == 2
    budgets = {b["name"]: b for b in ops["budgets"]}
    assert budgets["availability"]["within"] is True
    assert budgets["cost_per_question"]["value"] == pytest.approx(
        0.0001, abs=1e-6
    )  # one paid question / 2
    assert budgets["latency_p95"]["within"] is True
    assert client.get("/health").json()["tracing"] == "in-process"


def test_failed_question_counts_against_availability(client):
    first = client.post("/api/tutor/ask", json={"stage": "1-foundation", "question": "a?"})
    assert first.status_code == 200
    r = client.post("/api/tutor/ask", json={"stage": "1-foundation", "question": "again?"})
    assert r.status_code == 502  # the fake has run out of scripted answers
    ops = client.get("/api/operations").json()
    assert ops["questions"] == 2 and ops["failed"] == 1 and ops["availability"] == 0.5
    budgets = {b["name"]: b for b in ops["budgets"]}
    assert budgets["availability"]["within"] is False


def _walk(span):
    yield span
    for c in span["children"]:
        yield from _walk(c)
