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
