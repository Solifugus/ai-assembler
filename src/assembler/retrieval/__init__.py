"""Retrieval: chunking, embeddings, hybrid search, reranking. Arrives with iteration 3."""

from typing import Protocol

from pydantic import BaseModel


class Hit(BaseModel):
    chunk: str
    parent: str
    score: float
    source: str


class Retriever(Protocol):
    async def search(self, query: str, k: int = 8) -> list[Hit]: ...
