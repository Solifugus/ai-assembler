"""The exact and semantic caches: in memory, through the service, and on Redis."""

import json
import os

import pytest
import redis.asyncio as aioredis
from fastapi.testclient import TestClient

from assembler.api.app import create_app
from assembler.cache import MemoryCache, RedisCache, cache_key
from tests.fakes import FakeProvider

ANSWER = {"answer": "SSE.", "citations": [], "next_task": None, "confidence": 0.7}


async def test_memory_cache_exact_semantic_and_expiry():
    now = [1000.0]
    cache = MemoryCache(clock=lambda: now[0])
    assert await cache.get("k") is None
    await cache.put("k", {"a": 1}, ttl_seconds=10)
    assert await cache.get("k") == {"a": 1}
    now[0] += 11
    assert await cache.get("k") is None  # expired

    fake = FakeProvider()
    v1 = fake._vector("why does the assembler use sse")
    v2 = fake._vector("why does the assembler use sse today")  # one extra word: close
    v3 = fake._vector("postgres migrations transactional ddl")
    await cache.semantic_put("scope", v1, {"a": 1}, ttl_seconds=10)
    assert await cache.semantic_get("scope", v2, threshold=0.9) == {"a": 1}
    assert await cache.semantic_get("scope", v3, threshold=0.9) is None
    assert await cache.semantic_get("other", v1, threshold=0.9) is None  # scopes are separate
    stats = await cache.stats()
    assert (stats.exact_hits, stats.semantic_hits, stats.misses) == (1, 1, 4)
    assert cache_key("a", 1) == cache_key("a", 1) != cache_key("a", 2)


def test_tutor_answers_are_cached_exactly_then_semantically(settings):
    settings.default_provider = "fake"
    settings.semantic_threshold = 0.8  # the fake's hashed bag of words is coarser than a model
    fake = FakeProvider(structured_texts=[json.dumps(ANSWER), json.dumps(ANSWER)])
    with TestClient(create_app(settings, providers={"fake": fake})) as client:
        ask = lambda q: client.post(  # noqa: E731
            "/api/tutor/ask", json={"stage": "1-foundation", "question": q}
        ).json()
        first = ask("Why does the assembler use SSE for events?")
        assert first["cached"] is None
        again = ask("why does the assembler use sse for events?")  # case and spacing differ
        assert again["cached"] == "exact" and again["answer"] == first["answer"]
        close = ask("Why does the assembler use SSE for events please?")
        assert close["cached"] == "semantic"
        other = ask("How do migrations work?")
        assert other["cached"] is None
        assert sum(1 for c in fake.calls if c[0] == "structured") == 2
        health = client.get("/health").json()
        assert health["cache"]["exact_hits"] == 1 and health["cache"]["semantic_hits"] == 1

        # Explanations: the second stream replays the stored text without a model call.
        before = len(fake.calls)
        with client.stream("GET", "/api/tutor/explain?stage=1-foundation&concept=sse") as s:
            list(s.iter_lines())
        with client.stream("GET", "/api/tutor/explain?stage=1-foundation&concept=sse") as s:
            lines = [line for line in s.iter_lines() if line.startswith("data:")]
        text = "".join(json.loads(line[5:]).get("text", "") for line in lines)
        assert text.strip() == "hello from fake"  # the fake's stream text, replayed
        assert sum(1 for c in fake.calls[before:] if c[0] == "stream") == 1


def test_cache_can_be_switched_off(settings):
    settings.default_provider = "fake"
    settings.cache = "off"
    fake = FakeProvider(structured_texts=[json.dumps(ANSWER), json.dumps(ANSWER)])
    with TestClient(create_app(settings, providers={"fake": fake})) as client:
        for _ in range(2):
            body = client.post(
                "/api/tutor/ask", json={"stage": "1-foundation", "question": "SSE?"}
            ).json()
            assert body["cached"] is None
        assert client.get("/health").json()["cache"] is None
        assert client.get("/ready").json() == {"ready": True, "store": "memory", "cache": "off"}
    assert sum(1 for c in fake.calls if c[0] == "structured") == 2


async def test_redis_cache_round_trip(settings):
    """Skipped when Redis is unreachable or older than 8 (no vector sets)."""
    url = os.environ.get("ASSEMBLER_TEST_REDIS_URL", settings.redis_url)
    cache = RedisCache(url, prefix=f"assembler:test:{os.getpid()}")
    try:
        if not await cache.ping():
            pytest.skip("redis unavailable")
        if not await cache.supports_vectors():
            pytest.skip("redis without vector sets (older than 8)")
    except (aioredis.RedisError, OSError) as e:
        pytest.skip(f"redis unavailable: {e}")
    try:
        await cache.clear()
        assert await cache.get("missing") is None
        await cache.put("k", {"a": 1}, ttl_seconds=60)
        assert await cache.get("k") == {"a": 1}

        fake = FakeProvider()
        v1 = fake._vector("why does the assembler use sse")
        v2 = fake._vector("why does the assembler use sse today")
        v3 = fake._vector("postgres migrations transactional ddl")
        await cache.semantic_put("s", v1, {"hit": True}, ttl_seconds=60)
        assert await cache.semantic_get("s", v2, threshold=0.9) == {"hit": True}
        assert await cache.semantic_get("s", v3, threshold=0.9) is None
        # A value that expired leaves its vector behind until the next hit removes it.
        await cache.put(f"semantic:s:{cache_key(v1)}", {"hit": True}, ttl_seconds=1)
        import asyncio

        await asyncio.sleep(1.2)
        assert await cache.semantic_get("s", v1, threshold=0.9) is None
        stats = await cache.stats()
        assert (stats.exact_hits, stats.semantic_hits, stats.misses, stats.cache) == (
            1,
            1,
            3,
            "redis",
        )
    finally:
        await cache.clear()
        await cache.close()
