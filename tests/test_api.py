import json


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["stages"] == 5


def test_stages_and_detail(client):
    stages = client.get("/api/stages").json()
    assert [s["id"] for s in stages][:2] == ["1-foundation", "2-model-consumption"]
    detail = client.get("/api/stages/1-foundation").json()
    assert detail["tasks"][0]["id"] == "service-skeleton"
    assert client.get("/api/stages/9-nope").status_code == 404


def test_lesson_is_served_as_text(client):
    res = client.get("/api/stages/1-foundation/lesson")
    assert res.status_code == 200
    assert res.text.startswith("# Stage 1")


def test_pwa_shell_is_served(client):
    assert "<title>ai-assembler</title>" in client.get("/").text
    assert client.get("/app.js").status_code == 200
    assert client.get("/manifest.webmanifest").status_code == 200


def test_project_gate_flow(client, tmp_path):
    bad = client.post("/api/projects", json={"name": "x", "root": str(tmp_path / "missing")})
    assert bad.status_code == 400

    project = client.post("/api/projects", json={"name": "Demo App", "root": str(tmp_path)}).json()
    assert project["current_stage"] == "1-foundation"
    assert project["package"] == "demo_app"

    result = client.post(f"/api/projects/{project['id']}/gate").json()
    assert result["stage"] == "1-foundation"
    assert result["passed"] is False  # an empty directory has no pyproject.toml
    assert result["checks"][0]["kind"] == "path_exists"

    after = client.get(f"/api/projects/{project['id']}").json()
    assert after["current_stage"] == "1-foundation"
    assert "1-foundation" in after["gates"]


def test_events_stream_delivers_published_events(client, tmp_path):
    with client.stream("GET", "/api/events?limit=1") as stream:
        lines = stream.iter_lines()
        # The hello event comes first.
        assert next(line for line in lines if line.startswith("event:")) == "event: hello"
        client.post("/api/projects", json={"name": "demo", "root": str(tmp_path)})
        event_line = next(line for line in lines if line.startswith("event:"))
        data_line = next(line for line in lines if line.startswith("data:"))
    assert event_line == "event: project.created"
    assert json.loads(data_line[len("data:") :])["payload"] == {"name": "demo"}


def test_health_reports_store(client):
    assert client.get("/health").json()["store"] == "memory"


def test_pipeline_run_endpoints(mini_settings, project_dir):
    from fastapi.testclient import TestClient

    from assembler.api.app import create_app
    from tests.conftest import GOOD_HINT
    from tests.fakes import FakeProvider

    mini_settings.default_provider = "fake"
    fake = FakeProvider(structured_texts=[GOOD_HINT])
    with TestClient(create_app(mini_settings, providers={"fake": fake})) as client:
        project = client.post("/api/projects", json={"name": "p", "root": str(project_dir)}).json()
        idle = client.get(f"/api/projects/{project['id']}/run").json()
        assert idle["status"]["outcome"] == "idle"
        assert client.post("/api/projects/nope/run").status_code == 404

        status = client.post(f"/api/projects/{project['id']}/run").json()
        assert status["outcome"] == "failed"  # stage1.ok is absent
        assert status["hint"]["summary"]

        (project_dir / "stage1.ok").write_text("")
        status = client.post(f"/api/projects/{project['id']}/run").json()
        assert status["outcome"] == "paused"
        assert status["opened"] == "2-second"
        history = client.get(f"/api/projects/{project['id']}/run").json()
        assert history["checkpoints"][0]["next"] == ["advance"]


def test_mcp_is_mounted_over_http(client):
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        },
    }
    headers = {"accept": "application/json, text/event-stream"}
    for path in ("/mcp", "/mcp/"):
        with client.stream("POST", path, json=initialize, headers=headers) as res:
            assert res.status_code == 200, path
            assert res.headers.get("mcp-session-id")
            first = next(line for line in res.iter_lines() if line.startswith("data:"))
        body = json.loads(first[len("data:") :])
        assert body["result"]["serverInfo"]["name"] == "ai-assembler"
