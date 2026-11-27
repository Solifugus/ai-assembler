"""Stage 1: the service answers, and its contract is typed."""


def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_one_typed_resource_is_in_the_contract(client):
    spec = client.get("/openapi.json").json()
    resources = [path for path in spec["paths"] if path not in ("/health", "/ready")]
    assert resources, "add one resource route besides /health"
    schemas = spec.get("components", {}).get("schemas", {})
    assert schemas, "bodies are Pydantic models, so the OpenAPI document has component schemas"


def test_a_bad_body_is_rejected_before_your_code_runs(client):
    """Pick the POST route of your resource and send it a body with the wrong shape."""
    spec = client.get("/openapi.json").json()
    posts = [path for path, ops in spec["paths"].items() if "post" in ops]
    assert posts, "the resource needs a POST that creates it"
    res = client.post(posts[0], json={"this_field": "does not exist"})
    assert res.status_code == 422
