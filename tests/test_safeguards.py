"""Safeguards: the breaker, the resilient provider, idempotent tools, and the manifests."""

import asyncio
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from assembler.api.app import create_app
from assembler.models.provider import StructuredOutputError
from assembler.models.resilience import ResilientProvider
from assembler.safeguards import CircuitBreaker, CircuitOpenError, UpstreamError
from tests.fakes import FakeProvider, Pick

ROOT = Path(__file__).resolve().parents[1]


def test_breaker_opens_half_opens_and_closes():
    now = [0.0]
    b = CircuitBreaker("x", failure_threshold=2, reset_seconds=10, clock=lambda: now[0])
    assert b.allow() and b.status().state == "closed"
    b.record_failure(OSError("down"))
    assert b.allow()  # one failure is not a run
    b.record_failure(OSError("down"))
    assert b.status().state == "open" and not b.allow()
    now[0] += 10
    assert b.status().state == "half_open"
    assert b.allow() and not b.allow()  # exactly one trial at a time
    b.record_failure(OSError("still down"))
    assert b.status().state == "open"
    now[0] += 10
    assert b.allow()
    b.record_success()
    assert b.status().state == "closed" and b.status().failures == 0


class Flaky(FakeProvider):
    def __init__(self, failures: list[BaseException], delay: float = 0.0) -> None:
        super().__init__(structured_texts=['{"color": "red", "number": 1}'] * 5)
        self.failures = failures
        self.delay = delay

    async def complete(self, prompt, *, system=None, purpose=""):
        if self.failures:
            raise self.failures.pop(0)
        if self.delay:
            await asyncio.sleep(self.delay)
        return await super().complete(prompt, system=system, purpose=purpose)

    async def stream(self, prompt, *, system=None, purpose=""):
        yield "first "
        await asyncio.sleep(self.delay)
        yield "second"


async def test_resilient_provider_times_out_counts_and_opens():
    inner = Flaky([httpx.ConnectError("refused"), OSError("reset")], delay=0.2)
    breaker = CircuitBreaker("fake", failure_threshold=3, reset_seconds=60)
    provider = ResilientProvider(inner, breaker, timeout_seconds=0.05)
    assert provider.name == "fake" and provider.model == "fake-1"
    with pytest.raises(UpstreamError, match="ConnectError"):
        await provider.complete("hi")
    with pytest.raises(UpstreamError, match="OSError"):
        await provider.complete("hi")
    with pytest.raises(UpstreamError, match="timed out"):
        await provider.complete("hi")  # the slow success path, cut by the timeout
    assert breaker.status().state == "open"
    calls = len(inner.calls)
    with pytest.raises(CircuitOpenError):
        await provider.complete("hi")
    assert len(inner.calls) == calls  # the inner provider was not called while open

    # Model behaviour is not infrastructure: an invalid structured answer does not count.
    fresh = ResilientProvider(FakeProvider(structured_texts=["{}"]), CircuitBreaker("f"), 5)
    with pytest.raises(StructuredOutputError):
        await fresh.structured("p", Pick)
    assert fresh.breaker.status().failures == 0

    # A stream is bounded per chunk.
    slow = ResilientProvider(Flaky([], delay=0.2), CircuitBreaker("s"), timeout_seconds=0.05)
    got = []
    with pytest.raises(UpstreamError, match="timed out"):
        async for part in slow.stream("p"):
            got.append(part)
    assert got == ["first "]


def test_api_answers_503_while_the_provider_is_down(settings):
    settings.default_provider = "fake"
    settings.provider_timeout_seconds = 1
    settings.breaker_failures = 1
    fake = FakeProvider()

    async def boom(*a, **k):
        raise httpx.ConnectError("refused")

    fake.structured = boom  # type: ignore[method-assign]
    with TestClient(create_app(settings, providers={"fake": fake})) as client:
        res = client.post("/api/tutor/ask", json={"stage": "1-foundation", "question": "?"})
        assert res.status_code == 503 and "ConnectError" in res.text
        res = client.post("/api/tutor/ask", json={"stage": "1-foundation", "question": "?"})
        assert res.status_code == 503 and "breaker open" in res.text
        health = client.get("/health").json()
        assert health["providers"]["fake"]["state"] == "open"
        assert health["providers"]["fake"]["failures"] == 1


def test_create_project_is_idempotent(client, tmp_path):
    first = client.post("/api/projects", json={"name": "Demo", "root": str(tmp_path)}).json()
    again = client.post("/api/projects", json={"name": "Other name", "root": str(tmp_path)}).json()
    assert again["id"] == first["id"] and again["name"] == "Demo"
    assert len(client.get("/api/projects").json()) == 1


def test_kubernetes_manifests_are_complete():
    k8s = ROOT / "deploy" / "k8s"
    kustomization = yaml.safe_load((k8s / "kustomization.yaml").read_text())
    listed = set(kustomization["resources"])
    assert listed == {p.name for p in k8s.glob("*.yaml")} - {"kustomization.yaml"}
    docs = [d for name in listed for d in yaml.safe_load_all((k8s / name).read_text()) if d]
    kinds = {(d["kind"], d["metadata"]["name"]) for d in docs}
    assert {
        ("Deployment", "assembler"),
        ("Service", "assembler"),
        ("ConfigMap", "assembler-config"),
    } <= kinds
    deployment = next(
        d for d in docs if (d["kind"], d["metadata"]["name"]) == ("Deployment", "assembler")
    )
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["readinessProbe"]["httpGet"]["path"] == "/ready"
    assert container["livenessProbe"]["httpGet"]["path"] == "/health"
    assert {e["configMapRef"]["name"] for e in container["envFrom"] if "configMapRef" in e} == {
        "assembler-config"
    }
    secret = next(d for d in docs if d["kind"] == "Secret")
    assert secret["stringData"]["ANTHROPIC_API_KEY"] == ""  # a placeholder, never a value
    kind = yaml.safe_load((ROOT / "deploy" / "kind.yaml").read_text())
    assert kind["nodes"][0]["extraPortMappings"][0]["containerPort"] == 30080
