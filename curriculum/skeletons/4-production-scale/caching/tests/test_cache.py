"""Stage 4: exact hits honour the TTL; semantic hits need the threshold."""

from <project>.cache.semantic import MemoryCache


async def test_exact_round_trip_and_expiry():
    cache = MemoryCache()
    await cache.put("k", {"answer": 1}, ttl_seconds=60)
    assert await cache.get("k") == {"answer": 1}
    await cache.put("gone", {"answer": 2}, ttl_seconds=0)
    assert await cache.get("gone") is None
    assert cache.stats().exact_hits == 1


async def test_semantic_hit_above_threshold_and_miss_below():
    cache = MemoryCache()
    await cache.semantic_put("scope", [1.0, 0.0], {"answer": "a"}, ttl_seconds=60)
    assert await cache.semantic_get("scope", [0.99, 0.1], threshold=0.95) == {"answer": "a"}
    assert await cache.semantic_get("scope", [0.0, 1.0], threshold=0.95) is None
    assert await cache.semantic_get("other", [1.0, 0.0], threshold=0.95) is None, "scopes differ"
