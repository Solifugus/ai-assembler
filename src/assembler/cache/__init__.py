"""Caching: exact-match and semantic, on Redis. Arrives with iteration 4."""

from typing import Any, Protocol


class Cache(Protocol):
    async def get(self, key: str) -> Any | None: ...

    async def put(self, key: str, value: Any, ttl_seconds: int) -> None: ...

    async def semantic_get(self, embedding: list[float]) -> Any | None: ...
