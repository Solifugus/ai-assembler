"""Two-pass hybrid search: lexical and dense candidates fused by rank, then reranked.

The first pass asks the index two questions at once, lexical (the exact identifier,
the rare word) and dense (the paraphrase), and merges the two lists by reciprocal rank
fusion, which needs no calibration between a text score and a cosine. The second pass
reranks the merged candidates against the query. Each hit records the rank each pass
gave it, so a chunking or reranking change can be inspected rather than assumed. See
docs/design.md §5.1 and §5.3.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

from pydantic import BaseModel

from assembler import log
from assembler.models.ledger import UsageLedger
from assembler.models.provider import NotSupportedError, Provider, ProviderError
from assembler.observability import Telemetry
from assembler.retrieval.index import ChunkIndex, Scored
from assembler.retrieval.rerank import Reranker

logger = log.get(__name__)

RRF_K = 60  # the constant in 1 / (k + rank); 60 is the value from the original paper


class Hit(BaseModel):
    chunk_id: str
    text: str  # the child that matched
    parent: str  # the section it sits in, what the model reads
    heading: str
    source: str
    score: float  # the reranker's score (or the fusion score without a reranker)
    fusion: float
    lexical_rank: int | None = None
    dense_rank: int | None = None


class Retriever(Protocol):
    async def search(
        self, query: str, k: int = 6, *, vector: list[float] | None = None
    ) -> list[Hit]: ...


def fuse(*rankings: list[Scored], k: int = RRF_K) -> dict[str, tuple[float, list[int | None]]]:
    """Reciprocal rank fusion: each list contributes 1/(k + rank) per id."""
    fused: dict[str, tuple[float, list[int | None]]] = {}
    for which, ranking in enumerate(rankings):
        for rank, scored in enumerate(ranking, start=1):
            score, ranks = fused.get(scored.chunk_id, (0.0, [None] * len(rankings)))
            ranks = list(ranks)
            ranks[which] = rank
            fused[scored.chunk_id] = (score + 1.0 / (k + rank), ranks)
    return fused


Publish = Callable[..., Awaitable[None]]


class HybridRetriever:
    def __init__(
        self,
        index: ChunkIndex,
        embedder: Provider | None,
        reranker: Reranker,
        ledger: UsageLedger,
        *,
        candidates: int = 20,
        rerank_candidates: int = 10,
        publish: Publish | None = None,
        telemetry: Telemetry | None = None,
    ) -> None:
        self.index = index
        self.embedder = embedder
        self.reranker = reranker
        self._ledger = ledger
        self._candidates = candidates
        self._rerank = rerank_candidates
        self._publish = publish
        self._telemetry = telemetry or Telemetry(store_size=1)

    async def embed_query(self, query: str) -> list[float] | None:
        """The query's embedding, or None when there is no embedder or it failed."""
        if self.embedder is None:
            return None
        try:
            vectors, usage = await self.embedder.embed([query], purpose="retrieval.query")
        except (NotSupportedError, ProviderError, OSError) as e:
            logger.warning("query embedding failed, lexical only: %s", e)
            return None
        await self._ledger.record(usage)
        return vectors[0]

    async def search(
        self, query: str, k: int = 6, *, vector: list[float] | None = None
    ) -> list[Hit]:
        """`vector` is the query's embedding when the caller already has it (the cache does)."""
        with self._telemetry.span("retrieval.search", k=k, index=self.index.name) as span:
            n = max(self._candidates, k)
            with self._telemetry.span("retrieval.first_pass", candidates=n):
                if vector is None:
                    vector, lexical = await asyncio.gather(
                        self.embed_query(query), self.index.lexical(query, n)
                    )
                else:
                    lexical = await self.index.lexical(query, n)
                dense = await self.index.dense(vector, n) if vector is not None else []
            fused = fuse(lexical, dense)
            span.set_attributes({"lexical": len(lexical), "dense": len(dense), "fused": len(fused)})
            # The reranker reads fewer than the fusion pool: a small model scores ten
            # passages well and twenty badly, and the pool's job (recall) is done once
            # they are fused. One candidate per parent: the model reads parents, so two
            # children of one section would be the same passage twice.
            pool = sorted(fused.items(), key=lambda item: -item[1][0])
            if not pool:
                return []
            children = await self.index.chunks([cid for cid, _ in pool])
            ordered: list = []
            seen_parents: set[str] = set()
            for cid, _ in pool:
                child = children.get(cid)
                if child is None or (child.parent_id or cid) in seen_parents:
                    continue
                seen_parents.add(child.parent_id or cid)
                ordered.append(child)
                if len(ordered) >= max(self._rerank, k):
                    break
            parents = await self.index.chunks(sorted({c.parent_id for c in ordered if c.parent_id}))
            passages = [f"{c.heading}\n{c.text}" for c in ordered]
            with self._telemetry.span(
                "retrieval.rerank", reranker=self.reranker.name, candidates=len(passages)
            ):
                ranking = await self.reranker.rerank(query, passages, k)
        hits = []
        for index, score in ranking:
            child = ordered[index]
            fusion, ranks = fused[child.id]
            parent = parents.get(child.parent_id or "")
            hits.append(
                Hit(
                    chunk_id=child.id,
                    text=child.text,
                    parent=parent.text if parent else child.text,
                    heading=child.heading,
                    source=child.source,
                    score=score,
                    fusion=fusion,
                    lexical_rank=ranks[0],
                    dense_rank=ranks[1],
                )
            )
        if self._publish:
            await self._publish(
                "retrieval.search",
                payload={
                    "query": query[:200],
                    "lexical": len(lexical),
                    "dense": len(dense),
                    "returned": len(hits),
                    "reranker": self.reranker.name,
                },
            )
        return hits
