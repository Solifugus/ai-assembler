"""The cache protocol and its memory implementation.

An exact cache answers "this very question again"; a semantic cache answers "a question
close enough to one already answered", by the cosine similarity of the two questions'
embeddings above a threshold. Both hold JSON values with a time to live. The memory
implementation is for tests and for running without Redis; it scans its vectors, which
is fine for the few hundred entries one process accumulates. See docs/design.md §5.1.
"""

import hashlib
import json
import math
import time
from typing import Any, Protocol

from pydantic import BaseModel


class CacheStats(BaseModel):
    exact_hits: int = 0
    semantic_hits: int = 0
    misses: int = 0
    cache: str = "memory"


def cache_key(*parts: Any) -> str:
    """A stable key from the parts that make two requests the same."""
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


class Cache(Protocol):
    name: str

    async def get(self, key: str) -> Any | None: ...
    async def put(self, key: str, value: Any, ttl_seconds: int) -> None: ...
    async def semantic_get(
        self, scope: str, vector: list[float], threshold: float
    ) -> Any | None: ...
    async def semantic_put(
        self, scope: str, vector: list[float], value: Any, ttl_seconds: int
    ) -> None: ...
    async def stats(self) -> CacheStats: ...
    async def ping(self) -> bool: ...


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb) if na and nb else 0.0


class MemoryCache:
    name = "memory"

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self._exact: dict[str, tuple[float, Any]] = {}
        self._vectors: dict[str, list[tuple[list[float], str]]] = {}  # scope -> (vector, key)
        self._stats = CacheStats(cache=self.name)

    def _live(self, key: str) -> Any | None:
        entry = self._exact.get(key)
        if entry is None:
            return None
        expires, value = entry
        if expires <= self._clock():
            del self._exact[key]
            return None
        return value

    async def get(self, key: str) -> Any | None:
        value = self._live(key)
        if value is None:
            self._stats.misses += 1
        else:
            self._stats.exact_hits += 1
        return value

    async def put(self, key: str, value: Any, ttl_seconds: int) -> None:
        self._exact[key] = (self._clock() + ttl_seconds, value)

    async def semantic_get(self, scope: str, vector: list[float], threshold: float) -> Any | None:
        best, best_key = 0.0, None
        for stored, key in self._vectors.get(scope, []):
            score = cosine(vector, stored)
            if score > best:
                best, best_key = score, key
        if best_key is not None and best >= threshold:
            value = self._live(best_key)
            if value is not None:
                self._stats.semantic_hits += 1
                return value
            self._vectors[scope] = [(v, k) for v, k in self._vectors[scope] if k != best_key]
        self._stats.misses += 1
        return None

    async def semantic_put(
        self, scope: str, vector: list[float], value: Any, ttl_seconds: int
    ) -> None:
        key = f"semantic:{scope}:{cache_key(vector)}"
        await self.put(key, value, ttl_seconds)
        entries = self._vectors.setdefault(scope, [])
        entries[:] = [(v, k) for v, k in entries if k != key]
        entries.append((vector, key))

    async def stats(self) -> CacheStats:
        return self._stats.model_copy()

    async def ping(self) -> bool:
        return True
