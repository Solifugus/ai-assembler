"""The Redis cache: keys with a TTL for exact matches, vector sets for semantic ones.

Redis 8 answers nearest-vector queries natively (`VADD`, `VSIM`), so the semantic
cache is one vector set per scope and one value key per entry. Vector set elements do
not expire on their own; the value key does, and an element whose value is gone is
removed when it is next found. `VSIM` scores run from 1 (identical) to 0 (opposite),
that is (1 + cosine) / 2, so the cosine threshold is converted. See docs/design.md §6.
"""

import json
from typing import Any

import redis.asyncio as redis

from assembler import log
from assembler.cache.cache import CacheStats, cache_key

logger = log.get(__name__)

PREFIX = "assembler:cache"


class RedisCache:
    name = "redis"

    def __init__(self, url: str, *, timeout_seconds: float = 2.0, prefix: str = PREFIX) -> None:
        self._prefix = prefix
        self._redis = redis.from_url(
            url,
            decode_responses=True,
            socket_timeout=timeout_seconds,
            socket_connect_timeout=timeout_seconds,
        )

    async def close(self) -> None:
        await self._redis.aclose()

    def _value_key(self, key: str) -> str:
        return f"{self._prefix}:value:{key}"

    def _set_key(self, scope: str) -> str:
        return f"{self._prefix}:vectors:{scope}"

    async def _count(self, field: str) -> None:
        await self._redis.hincrby(f"{self._prefix}:stats", field, 1)

    async def clear(self) -> int:
        """Deletes every key under this cache's prefix; returns how many. Tests use it."""
        keys = [k async for k in self._redis.scan_iter(f"{self._prefix}:*")]
        return await self._redis.delete(*keys) if keys else 0

    async def get(self, key: str) -> Any | None:
        raw = await self._redis.get(self._value_key(key))
        await self._count("exact_hits" if raw is not None else "misses")
        return json.loads(raw) if raw is not None else None

    async def put(self, key: str, value: Any, ttl_seconds: int) -> None:
        await self._redis.set(self._value_key(key), json.dumps(value), ex=ttl_seconds)

    async def semantic_get(self, scope: str, vector: list[float], threshold: float) -> Any | None:
        found = await self._redis.execute_command(
            "VSIM", self._set_key(scope), "VALUES", len(vector), *vector, "WITHSCORES", "COUNT", 1
        )
        # redis-py returns WITHSCORES as {element: score} (RESP3) or a flat list (RESP2).
        if isinstance(found, dict):
            found = [x for pair in found.items() for x in pair]
        if found:
            element, score = found[0], float(found[1])
            if score >= (1.0 + threshold) / 2.0:
                raw = await self._redis.get(self._value_key(element))
                if raw is not None:
                    await self._count("semantic_hits")
                    return json.loads(raw)
                await self._redis.execute_command("VREM", self._set_key(scope), element)
        await self._count("misses")
        return None

    async def semantic_put(
        self, scope: str, vector: list[float], value: Any, ttl_seconds: int
    ) -> None:
        element = f"semantic:{scope}:{cache_key(vector)}"
        await self.put(element, value, ttl_seconds)
        await self._redis.execute_command(
            "VADD", self._set_key(scope), "VALUES", len(vector), *vector, element
        )

    async def stats(self) -> CacheStats:
        raw = await self._redis.hgetall(f"{self._prefix}:stats")
        return CacheStats(cache=self.name, **{k: int(v) for k, v in raw.items()})

    async def ping(self) -> bool:
        try:
            return bool(await self._redis.ping())
        except (redis.RedisError, OSError) as e:
            logger.warning("redis ping failed: %s", e)
            return False

    async def supports_vectors(self) -> bool:
        """Vector sets arrived in Redis 8; an older server has no VADD."""
        try:
            await self._redis.execute_command("VCARD", f"{self._prefix}:probe")
        except redis.ResponseError as e:
            if "unknown command" in str(e).lower():
                return False
            raise
        return True
