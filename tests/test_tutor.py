import json


def test_models_endpoint_lists_default(client):
    models = client.get("/api/models").json()
    assert models == [{"name": "fake", "model": "fake-1", "default": True}]


def test_tutor_ask_returns_typed_answer_and_records_usage(client, fake):
    res = client.post(
        "/api/tutor/ask", json={"stage": "1-foundation", "question": "SSE or WebSockets?"}
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["next_task"] == "streaming-endpoint"
    # The corpus is empty, so the lesson's own sections were the passages: [1] is real, [99] is not.
    assert [c["ref"] for c in body["citations"]] == [1]
    assert body["citations"][0]["source"].endswith("1-foundation/lesson.md")
    assert body["passages"] > 1
    # The question is embedded for the dense pass, then the typed answer is requested.
    assert [c[0] for c in fake.calls] == ["embed", "structured"]
    usage = client.get("/api/usage").json()
    assert usage["totals"]["calls"] == 2
    assert [u["purpose"] for u in usage["recent"]] == ["retrieval.query", "tutor.ask"]


def test_tutor_ask_rejects_unknown_stage_or_provider(client):
    assert client.post("/api/tutor/ask", json={"stage": "9-x", "question": "?"}).status_code == 404
    res = client.post(
        "/api/tutor/ask", json={"stage": "1-foundation", "question": "?", "provider": "nope"}
    )
    assert res.status_code == 400


def test_tutor_ask_drops_next_task_not_in_stage(settings):
    from fastapi.testclient import TestClient

    from assembler.api.app import create_app
    from tests.fakes import FakeProvider

    answer = json.dumps({"answer": "x", "citations": [], "next_task": "made-up", "confidence": 0.5})
    settings.default_provider = "fake"
    with TestClient(
        create_app(settings, providers={"fake": FakeProvider(structured_texts=[answer])})
    ) as c:
        body = c.post("/api/tutor/ask", json={"stage": "1-foundation", "question": "?"}).json()
    assert body["next_task"] is None


def test_tutor_ask_reports_failure_after_retries(settings):
    from fastapi.testclient import TestClient

    from assembler.api.app import create_app
    from tests.fakes import FakeProvider

    settings.default_provider = "fake"
    settings.structured_max_attempts = 2
    with TestClient(
        create_app(settings, providers={"fake": FakeProvider(structured_texts=["{}", "{}"])})
    ) as c:
        res = c.post("/api/tutor/ask", json={"stage": "1-foundation", "question": "?"})
        assert res.status_code == 502
        recent = c.get("/api/usage").json()["recent"]
        assert sum(1 for u in recent if u["purpose"] == "tutor.ask") == 2


def test_tutor_explain_streams_tokens_then_done(client):
    with client.stream("GET", "/api/tutor/explain?stage=1-foundation&concept=sse") as stream:
        lines = [line for line in stream.iter_lines() if line]
    events = [line.split(" ", 1)[1] for line in lines if line.startswith("event:")]
    assert events[:-1] and set(events[:-1]) == {"token"}
    assert events[-1] == "done"
    datas = [json.loads(line[len("data:") :]) for line in lines if line.startswith("data:")]
    text = "".join(d["text"] for d in datas if "text" in d)
    assert text.strip() == "SSE is plain HTTP and reconnects itself."
    assert client.get("/api/usage").json()["recent"][-1]["purpose"] == "tutor.explain"
