"""The deterministic and semantic layers.

Deterministic checks are what code can decide without a model: required phrases
present, forbidden ones absent, a citation to the expected source, the next task a real
one. They are cheap, exact and the first thing to run. The semantic layer scores the
answer against the reference by embedding cosine, which tolerates paraphrase where a
phrase check does not, and scores retrieval by whether the expected source came back
and how high. See docs/design.md §5.1.
"""

from pydantic import BaseModel

from assembler.cache.cache import cosine
from assembler.evals.golden import GoldenItem, RetrievalItem
from assembler.retrieval.search import Hit
from assembler.tutor import TutorAnswer


class LayerScore(BaseModel):
    """One check's outcome. `score` is 0..1; `passed` is the thresholded view."""

    layer: str
    name: str
    score: float
    passed: bool
    detail: str = ""


def _contains(text: str, phrase: str) -> bool:
    """`phrase` may be alternatives separated by '|'; any one present counts."""
    return any(alt.strip().lower() in text for alt in phrase.split("|") if alt.strip())


def deterministic(item: GoldenItem, answer: TutorAnswer) -> list[LayerScore]:
    text = answer.answer.lower()
    scores: list[LayerScore] = []
    if item.must_mention:
        missing = [p for p in item.must_mention if not _contains(text, p)]
        scores.append(
            LayerScore(
                layer="deterministic",
                name="mentions",
                score=1 - len(missing) / len(item.must_mention),
                passed=not missing,
                detail=("missing: " + ", ".join(missing)) if missing else "all required present",
            )
        )
    if item.must_not_mention:
        present = [p for p in item.must_not_mention if _contains(text, p)]
        scores.append(
            LayerScore(
                layer="deterministic",
                name="avoids",
                score=1 - len(present) / len(item.must_not_mention),
                passed=not present,
                detail="present: " + ", ".join(present) if present else "no forbidden phrase",
            )
        )
    if item.sources:
        cited = [c.source for c in answer.citations]
        hit = any(src.endswith(s) for src in cited for s in item.sources)
        scores.append(
            LayerScore(
                layer="deterministic",
                name="cites_source",
                score=1.0 if hit else 0.0,
                passed=hit,
                detail=f"cited {', '.join(cited) or 'nothing'}; expected {', '.join(item.sources)}",
            )
        )
    if item.next_task is not None:
        ok = answer.next_task == item.next_task
        scores.append(
            LayerScore(
                layer="deterministic",
                name="next_task",
                score=1.0 if ok else 0.0,
                passed=ok,
                detail=f"got {answer.next_task!r}, expected {item.next_task!r}",
            )
        )
    return scores


def semantic(similarity: float, threshold: float = 0.5) -> LayerScore:
    return LayerScore(
        layer="semantic",
        name="similarity",
        score=max(0.0, min(1.0, similarity)),
        passed=similarity >= threshold,
        detail=f"cosine {similarity:.3f} between the answer and the reference",
    )


def similarity(a: list[float], b: list[float]) -> float:
    return cosine(a, b)


def retrieval(item: RetrievalItem, hits: list[Hit]) -> LayerScore:
    """Hit rate and reciprocal rank in one: score is 1/rank of the first matching hit."""
    for rank, hit in enumerate(hits, start=1):
        if hit.source.endswith(item.source) and (
            item.heading is None or item.heading.lower() in hit.heading.lower()
        ):
            return LayerScore(
                layer="retrieval",
                name="found",
                score=1.0 / rank,
                passed=True,
                detail=f"{item.source} at rank {rank} ({hit.heading})",
            )
    found = ", ".join(f"{h.source.rsplit('/', 1)[-1]} § {h.heading}" for h in hits[:3])
    return LayerScore(
        layer="retrieval",
        name="found",
        score=0.0,
        passed=False,
        detail=f"{item.source} not in {len(hits)} hits; top: {found or 'none'}",
    )
