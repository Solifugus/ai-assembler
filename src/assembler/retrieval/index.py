"""The chunk index: one protocol, a memory implementation and a Postgres one.

Both answer the same two first-pass questions, lexical and dense, with the top k chunk
ids and scores, and hand back chunks by id. The memory index ranks with BM25 and cosine
in process; Postgres ranks with `ts_rank_cd` over a `tsvector` and with pgvector's
cosine distance under an HNSW index. See docs/design.md §5.1.
"""

import math
import re
from typing import NamedTuple, Protocol

from pydantic import BaseModel
from rank_bm25 import BM25Okapi

from assembler.db import Database
from assembler.retrieval.chunking import Chunk, Document

TOKEN = re.compile(r"[a-z0-9_]+")
STOPWORDS = frozenset(
    "a an and are as at be by for from has in is it its of on or that the this to was "
    "were with which you your we our".split()
)


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOPWORDS]


class Scored(NamedTuple):
    chunk_id: str
    score: float


class StoredChunk(Chunk):
    source: str  # the document path


class CorpusStatus(BaseModel):
    documents: int
    chunks: int  # children: the units search matches
    embedded: int
    index: str


class ChunkIndex(Protocol):
    name: str

    async def replace_document(
        self, document: Document, chunks: list[Chunk], embeddings: dict[str, list[float]]
    ) -> None: ...
    async def delete_document(self, document_id: str) -> None: ...
    async def documents(self) -> list[Document]: ...
    async def lexical(self, query: str, k: int) -> list[Scored]: ...
    async def dense(self, vector: list[float], k: int) -> list[Scored]: ...
    async def chunks(self, ids: list[str]) -> dict[str, StoredChunk]: ...
    async def stats(self) -> CorpusStatus: ...


class MemoryIndex:
    name = "memory"

    def __init__(self) -> None:
        self._documents: dict[str, Document] = {}
        self._chunks: dict[str, StoredChunk] = {}
        self._embeddings: dict[str, list[float]] = {}
        self._bm25: BM25Okapi | None = None
        self._bm25_ids: list[str] = []
        self._bm25_terms: list[set[str]] = []

    def _children(self) -> list[StoredChunk]:
        return [c for c in self._chunks.values() if c.parent_id is not None]

    def _lexical_index(self) -> tuple[BM25Okapi | None, list[str]]:
        if self._bm25 is None:
            children = self._children()
            self._bm25_ids = [c.id for c in children]
            corpus = [tokenize(f"{c.heading} {c.text}") for c in children]
            self._bm25_terms = [set(tokens) for tokens in corpus]
            self._bm25 = BM25Okapi(corpus) if corpus else None
        return self._bm25, self._bm25_ids

    async def replace_document(
        self, document: Document, chunks: list[Chunk], embeddings: dict[str, list[float]]
    ) -> None:
        await self.delete_document(document.id)
        self._documents[document.id] = document
        for c in chunks:
            self._chunks[c.id] = StoredChunk(**c.model_dump(), source=document.path)
            if c.id in embeddings:
                self._embeddings[c.id] = embeddings[c.id]
        self._bm25 = None

    async def delete_document(self, document_id: str) -> None:
        self._documents.pop(document_id, None)
        for cid in [c.id for c in self._chunks.values() if c.document_id == document_id]:
            del self._chunks[cid]
            self._embeddings.pop(cid, None)
        self._bm25 = None

    async def documents(self) -> list[Document]:
        docs = []
        for d in sorted(self._documents.values(), key=lambda d: d.path):
            children = [c for c in self._chunks.values() if c.document_id == d.id and c.parent_id]
            embedded = not children or any(c.id in self._embeddings for c in children)
            docs.append(d.model_copy(update={"embedded": embedded}))
        return docs

    async def lexical(self, query: str, k: int) -> list[Scored]:
        bm25, ids = self._lexical_index()
        terms = tokenize(query)
        if bm25 is None or not terms:
            return []
        # BM25's idf goes negative when a term is in most of a small corpus, so the filter
        # is "shares a query term", not "scores above zero"; the order is still by score.
        wanted = set(terms)
        scores = bm25.get_scores(terms)
        ranked = sorted(
            (
                (cid, float(score))
                for cid, score, chunk_terms in zip(ids, scores, self._bm25_terms, strict=True)
                if wanted & chunk_terms
            ),
            key=lambda s: -s[1],
        )
        return [Scored(cid, score) for cid, score in ranked[:k]]

    async def dense(self, vector: list[float], k: int) -> list[Scored]:
        norm = math.sqrt(sum(x * x for x in vector))
        if not norm:
            return []
        scored = []
        for cid, emb in self._embeddings.items():
            if len(emb) != len(vector):
                continue
            enorm = math.sqrt(sum(x * x for x in emb))
            if enorm:
                dot = sum(a * b for a, b in zip(vector, emb, strict=True))
                scored.append(Scored(cid, dot / (norm * enorm)))
        scored.sort(key=lambda s: -s.score)
        return scored[:k]

    async def chunks(self, ids: list[str]) -> dict[str, StoredChunk]:
        return {cid: self._chunks[cid] for cid in ids if cid in self._chunks}

    async def stats(self) -> CorpusStatus:
        children = self._children()
        return CorpusStatus(
            documents=len(self._documents),
            chunks=len(children),
            embedded=sum(1 for c in children if c.id in self._embeddings),
            index=self.name,
        )


def vector_literal(vector: list[float]) -> str:
    """pgvector's text form; cast with `::vector` in SQL, so no adapter is registered."""
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


class PostgresIndex:
    name = "postgres"

    def __init__(self, db: Database) -> None:
        self._db = db

    async def replace_document(
        self, document: Document, chunks: list[Chunk], embeddings: dict[str, list[float]]
    ) -> None:
        async with self._db.connection() as conn, conn.transaction():
            await conn.execute("DELETE FROM documents WHERE id = %s", (document.id,))
            await conn.execute(
                "INSERT INTO documents (id, path, title, digest) VALUES (%s, %s, %s, %s)",
                (document.id, document.path, document.title, document.digest),
            )
            for c in chunks:  # parents come first, so the parent_id reference holds
                vector = embeddings.get(c.id)
                await conn.execute(
                    "INSERT INTO chunks (id, document_id, parent_id, heading, position, text, "
                    "embedding) VALUES (%s, %s, %s, %s, %s, %s, %s::vector)",
                    (
                        c.id,
                        c.document_id,
                        c.parent_id,
                        c.heading,
                        c.position,
                        c.text,
                        vector_literal(vector) if vector else None,
                    ),
                )

    async def delete_document(self, document_id: str) -> None:
        async with self._db.connection() as conn:
            await conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))

    async def documents(self) -> list[Document]:
        async with self._db.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT d.id, d.path, d.title, d.digest, "
                    "NOT EXISTS (SELECT 1 FROM chunks c WHERE c.document_id = d.id "
                    "AND c.parent_id IS NOT NULL) "
                    "OR EXISTS (SELECT 1 FROM chunks c WHERE c.document_id = d.id "
                    "AND c.embedding IS NOT NULL) AS embedded "
                    "FROM documents d ORDER BY d.path"
                )
            ).fetchall()
        return [Document(**r) for r in rows]

    async def lexical(self, query: str, k: int) -> list[Scored]:
        # Any term may match (OR), as in BM25: the first pass is for recall, and
        # `websearch_to_tsquery` would demand every term and return nothing for most
        # questions. Terms come from `tokenize`, so the query string is safe for to_tsquery.
        terms = tokenize(query)
        if not terms:
            return []
        async with self._db.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT id, ts_rank_cd(tsv, q) AS score "
                    "FROM chunks, to_tsquery('english', %s) q "
                    "WHERE parent_id IS NOT NULL AND tsv @@ q ORDER BY score DESC LIMIT %s",
                    (" | ".join(terms), k),
                )
            ).fetchall()
        return [Scored(r["id"], float(r["score"])) for r in rows]

    async def dense(self, vector: list[float], k: int) -> list[Scored]:
        literal = vector_literal(vector)
        async with self._db.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT id, 1 - (embedding <=> %s::vector) AS score FROM chunks "
                    "WHERE embedding IS NOT NULL ORDER BY embedding <=> %s::vector LIMIT %s",
                    (literal, literal, k),
                )
            ).fetchall()
        return [Scored(r["id"], float(r["score"])) for r in rows]

    async def chunks(self, ids: list[str]) -> dict[str, StoredChunk]:
        if not ids:
            return {}
        async with self._db.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT c.id, c.document_id, c.parent_id, c.heading, c.position, c.text, "
                    "d.path AS source FROM chunks c JOIN documents d ON d.id = c.document_id "
                    "WHERE c.id = ANY(%s)",
                    (ids,),
                )
            ).fetchall()
        return {r["id"]: StoredChunk(**r) for r in rows}

    async def stats(self) -> CorpusStatus:
        async with self._db.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT (SELECT count(*) FROM documents) AS documents, "
                    "count(*) FILTER (WHERE parent_id IS NOT NULL) AS chunks, "
                    "count(*) FILTER (WHERE parent_id IS NOT NULL AND embedding IS NOT NULL) "
                    "AS embedded FROM chunks"
                )
            ).fetchone()
        return CorpusStatus(**row, index=self.name)
