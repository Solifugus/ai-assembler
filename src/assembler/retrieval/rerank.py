"""The second pass: rerank the fused candidates against the query.

Three implementations behind one protocol. `NoReranker` keeps the fusion order.
`LLMReranker` asks a provider to score each passage's relevance through
`structured()`, so it works with whatever model is running and with the fake provider
in tests. `CrossEncoderReranker` runs a sentence-transformers cross-encoder, the
production tool, behind the optional `rerank` dependency group because it pulls torch.
A reranker that fails falls back to the fusion order with a logged warning; a worse
ranking is a degraded answer, no answer is a failure.
"""

import asyncio
from typing import Protocol

from pydantic import BaseModel, Field

from assembler import log
from assembler.models.ledger import UsageLedger
from assembler.models.provider import Provider, ProviderError
from assembler.models.structured import StructuredFailure, structured

logger = log.get(__name__)

PASSAGE_CHARS = 700


class Reranker(Protocol):
    name: str

    async def rerank(self, query: str, passages: list[str], k: int) -> list[tuple[int, float]]:
        """The top k as (index into passages, score), best first."""
        ...


class NoReranker:
    name = "none"

    async def rerank(self, query: str, passages: list[str], k: int) -> list[tuple[int, float]]:
        return [(i, float(len(passages) - i)) for i in range(min(k, len(passages)))]


class PassageScore(BaseModel):
    passage: int = Field(description="The passage number as given")
    score: int = Field(ge=0, le=3, description="0 unrelated, 1 mentions, 2 relevant, 3 answers")


class Relevance(BaseModel):
    scores: list[PassageScore] = Field(description="One entry per passage")


RERANK_PROMPT = """Score how well each passage answers the question. 3: the passage answers \
it directly. 2: it is relevant and helps. 1: it mentions the topic only. 0: unrelated. \
Return one score for every passage number.

Question: {query}

{passages}"""


class LLMReranker:
    name = "llm"

    def __init__(self, provider: Provider, ledger: UsageLedger, max_attempts: int = 2) -> None:
        self._provider = provider
        self._ledger = ledger
        self._max_attempts = max_attempts

    async def rerank(self, query: str, passages: list[str], k: int) -> list[tuple[int, float]]:
        if not passages:
            return []
        listing = "\n\n".join(f"[{i + 1}] {p[:PASSAGE_CHARS]}" for i, p in enumerate(passages))
        try:
            result = await structured(
                self._provider,
                RERANK_PROMPT.format(query=query, passages=listing),
                Relevance,
                purpose="retrieval.rerank",
                max_attempts=self._max_attempts,
                on_usage=self._ledger.record,
            )
        except (StructuredFailure, ProviderError, OSError) as e:
            logger.warning("rerank failed, keeping fusion order: %s", e)
            return await NoReranker().rerank(query, passages, k)
        scores = {
            s.passage - 1: s.score for s in result.value.scores if 0 < s.passage <= len(passages)
        }
        # Ties keep the fusion order, so a model that scores everything equally changes nothing.
        order = sorted(range(len(passages)), key=lambda i: (-scores.get(i, 0), i))
        return [(i, float(scores.get(i, 0))) for i in order[:k]]


class CrossEncoderReranker:
    name = "cross-encoder"

    def __init__(self, model_name: str) -> None:
        self._model_name = model_name
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import CrossEncoder  # the optional `rerank` group

            self._model = CrossEncoder(self._model_name)
        return self._model

    async def rerank(self, query: str, passages: list[str], k: int) -> list[tuple[int, float]]:
        if not passages:
            return []
        try:
            model = await asyncio.to_thread(self._load)
            scores = await asyncio.to_thread(model.predict, [(query, p) for p in passages])
        except Exception as e:  # noqa: BLE001 — torch and model download failures of any kind
            logger.warning("cross-encoder unavailable, keeping fusion order: %s", e)
            return await NoReranker().rerank(query, passages, k)
        order = sorted(range(len(passages)), key=lambda i: -float(scores[i]))
        return [(i, float(scores[i])) for i in order[:k]]
