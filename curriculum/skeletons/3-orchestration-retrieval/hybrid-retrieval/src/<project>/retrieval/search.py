"""Two-pass hybrid search: lexical and dense fused by rank, then reranked.

Stage 3, task "Two-pass hybrid retrieval with reranking" (lesson 3, §4). Two signals
beat one: lexical search finds the exact identifier ("1002.9(b)(2)"), vector search
finds the paraphrase ("reasons must be specific"). Reciprocal rank fusion merges them
without calibrating a text score against a cosine: each list contributes 1/(k + rank)
per chunk and the sums are sorted, so a chunk both passes found rises. The second pass
reranks the fused candidates with a model that reads query and passage together, and
returns the top k as hits with their parent text and the ranks each pass gave them.
Measure recall at k on a labelled set (evals/golden/retrieval.yaml) before and after
the reranker; if it does not help on your model, say so and turn it off.

To write: `fuse` (pure, tested first), `HybridRetriever.search`, and `recall_at_k`.
"""

from collections.abc import Awaitable, Callable
from typing import Protocol

from pydantic import BaseModel

from <project>.retrieval.index import ChunkIndex, Scored

RRF_K = 60

Embed = Callable[[str], Awaitable[list[float]]]


class Hit(BaseModel):
    chunk_id: str
    text: str  # the parent's text: what the model reads
    heading: str
    source: str
    score: float
    lexical_rank: int | None
    dense_rank: int | None


class Reranker(Protocol):
    async def rerank(self, query: str, candidates: list[str], k: int) -> list[tuple[int, float]]:
        """(candidate index, score) for the top k, best first."""
        ...


def fuse(*rankings: list[Scored], k: int = RRF_K) -> dict[str, tuple[float, list[int | None]]]:
    """chunk id -> (fused score, the 1-based rank in each list or None)."""
    raise NotImplementedError("stage 3: 1/(k + rank) per list, summed")


class HybridRetriever:
    def __init__(
        self,
        index: ChunkIndex,
        embed: Embed | None,
        reranker: Reranker | None,
        *,
        pool: int = 20,
    ) -> None:
        self.index = index
        self.embed = embed
        self.reranker = reranker
        self.pool = pool

    async def search(self, query: str, k: int = 6) -> list[Hit]:
        """Both passes concurrently, fused, reranked, top k as hits with their parents."""
        raise NotImplementedError("stage 3")


def recall_at_k(hits: list[Hit], expected_source: str) -> float:
    """1.0 if a hit's source ends with `expected_source`, else 0.0; average over the set."""
    raise NotImplementedError("stage 3")
