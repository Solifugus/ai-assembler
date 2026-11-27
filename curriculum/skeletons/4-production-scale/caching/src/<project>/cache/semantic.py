"""Exact and semantic caching behind one protocol, in Redis and in memory.

Stage 4, task "Exact and semantic caching in Redis" (lesson 4, §3 and §4). The exact
cache keys a response on everything that determines it (provider, model, the input's
digest) with a TTL. The semantic cache keys on the input's embedding: a Redis 8 vector
set per scope answers "nearest cached input", and a hit counts only above a cosine
threshold you chose from data (pairs that should hit, pairs that should not, the curve
between them). Too low a threshold answers one question with another's answer; too high
never hits. Report the hit rate.

To write: `MemoryCache` (the tests, and the fallback when Redis is down) and
`RedisCache` (`VADD` / `VSIM` for the vector set, `SET ... EX` for exact keys). Caching
belongs in the service layer, not inside a provider: a provider cache would also cache
calls whose inputs change every time.
"""

from typing import Any, Protocol

from pydantic import BaseModel


class CacheStats(BaseModel):
    exact_hits: int = 0
    semantic_hits: int = 0
    misses: int = 0


class Cache(Protocol):
    async def get(self, key: str) -> Any | None: ...
    async def put(self, key: str, value: Any, ttl_seconds: int) -> None: ...
    async def semantic_get(
        self, scope: str, vector: list[float], threshold: float
    ) -> Any | None: ...
    async def semantic_put(
        self, scope: str, vector: list[float], value: Any, ttl_seconds: int
    ) -> None: ...
    def stats(self) -> CacheStats: ...


class MemoryCache:
    def __init__(self) -> None:
        self._exact: dict[str, tuple[Any, float]] = {}
        self._semantic: dict[str, list[tuple[list[float], Any, float]]] = {}
        self._stats = CacheStats()

    async def get(self, key: str) -> Any | None:
        raise NotImplementedError("stage 4: honour the TTL")

    async def put(self, key: str, value: Any, ttl_seconds: int) -> None:
        raise NotImplementedError("stage 4")

    async def semantic_get(self, scope: str, vector: list[float], threshold: float) -> Any | None:
        raise NotImplementedError("stage 4: nearest by cosine, hit only above threshold")

    async def semantic_put(
        self, scope: str, vector: list[float], value: Any, ttl_seconds: int
    ) -> None:
        raise NotImplementedError("stage 4")

    def stats(self) -> CacheStats:
        return self._stats


class RedisCache:
    def __init__(self, url: str, prefix: str = "<project>") -> None:
        self.url = url
        self.prefix = prefix

    async def get(self, key: str) -> Any | None:
        raise NotImplementedError("stage 4")

    async def put(self, key: str, value: Any, ttl_seconds: int) -> None:
        raise NotImplementedError("stage 4: SET with EX")

    async def semantic_get(self, scope: str, vector: list[float], threshold: float) -> Any | None:
        raise NotImplementedError("stage 4: VSIM WITHSCORES on the scope's vector set")

    async def semantic_put(
        self, scope: str, vector: list[float], value: Any, ttl_seconds: int
    ) -> None:
        raise NotImplementedError("stage 4: VADD plus the value under a TTL key")

    def stats(self) -> CacheStats:
        raise NotImplementedError("stage 4")
