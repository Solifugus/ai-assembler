"""The chunk index: lexical and dense search over children, in memory and in Postgres.

Stage 3, task "Two-pass hybrid retrieval with reranking" (lesson 3, §4). One protocol,
two implementations. The memory index (BM25 over the children with `rank_bm25`, cosine
in process) runs the tests and the service without a database; the Postgres index uses
full-text search (`tsvector`, `ts_rank_cd`, terms OR-ed for recall) and pgvector (an
HNSW cosine index). Your embedding model fixes the vector column's dimension, so a
different model is a new migration.

To write: both classes. `lexical` and `dense` return the top k children with scores;
`chunks` resolves ids to stored chunks (the retriever reads parents through them).
"""

from typing import NamedTuple, Protocol

from <project>.retrieval.chunking import Chunk, Document


class Scored(NamedTuple):
    chunk_id: str
    score: float


class ChunkIndex(Protocol):
    async def replace_document(
        self, document: Document, chunks: list[Chunk], vectors: dict[str, list[float]]
    ) -> None: ...
    async def lexical(self, query: str, k: int) -> list[Scored]: ...
    async def dense(self, vector: list[float], k: int) -> list[Scored]: ...
    async def chunks(self, ids: list[str]) -> dict[str, Chunk]: ...


class MemoryIndex:
    """BM25 and cosine in process; rebuilt by ingestion at start."""

    def __init__(self) -> None:
        self._chunks: dict[str, Chunk] = {}
        self._vectors: dict[str, list[float]] = {}

    async def replace_document(
        self, document: Document, chunks: list[Chunk], vectors: dict[str, list[float]]
    ) -> None:
        raise NotImplementedError("stage 3")

    async def lexical(self, query: str, k: int) -> list[Scored]:
        raise NotImplementedError("stage 3: BM25 over the children")

    async def dense(self, vector: list[float], k: int) -> list[Scored]:
        raise NotImplementedError("stage 3: cosine over the children's vectors")

    async def chunks(self, ids: list[str]) -> dict[str, Chunk]:
        return {i: self._chunks[i] for i in ids if i in self._chunks}


class PostgresIndex:
    """tsvector and pgvector; the migration that creates its tables is yours too."""

    def __init__(self, db) -> None:
        self._db = db

    async def replace_document(
        self, document: Document, chunks: list[Chunk], vectors: dict[str, list[float]]
    ) -> None:
        raise NotImplementedError("stage 3")

    async def lexical(self, query: str, k: int) -> list[Scored]:
        raise NotImplementedError("stage 3: ts_rank_cd, terms OR-ed")

    async def dense(self, vector: list[float], k: int) -> list[Scored]:
        raise NotImplementedError("stage 3: <=> on an HNSW index")

    async def chunks(self, ids: list[str]) -> dict[str, Chunk]:
        raise NotImplementedError("stage 3")
