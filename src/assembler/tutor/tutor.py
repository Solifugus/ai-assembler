"""The tutor answers questions about the current stage with a typed, cited response.

Every call is grounded the same way: the retriever returns the passages that match
the question (or the concept, or the failing gate checks), the prompt numbers them,
and the model cites passage numbers, which the tutor expands into `Citation`s with
their source and heading. A number outside the shown passages is dropped, so the
tutor cannot cite what it was not shown. When the corpus is empty, the sections of
the stage's own lesson stand in as the passages. The tutor explains, reviews and
hints; it does not write a task's deliverable. See docs/design.md §5.1 and §5.3.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from assembler import log
from assembler.models.ledger import UsageLedger
from assembler.models.provider import Provider
from assembler.models.structured import structured
from assembler.pipeline.stages import Curriculum, Stage, read_lesson
from assembler.retrieval.chunking import Document, chunk_document
from assembler.retrieval.search import Retriever

logger = log.get(__name__)

PASSAGE_CHARS = 2500  # what the model reads per passage
SNIPPET_CHARS = 300  # what a citation shows


class TutorQuestion(BaseModel):
    stage: str
    question: str = Field(min_length=1, max_length=4000)
    provider: str | None = None


class Passage(BaseModel):
    """One numbered passage shown to the model."""

    ref: int
    source: str
    heading: str
    text: str
    snippet: str


class Citation(BaseModel):
    ref: int = Field(description="The passage number")
    source: str
    heading: str
    text: str = Field(description="The matched part of the passage")


class TutorDraft(BaseModel):
    """What the model returns; the tutor turns passage numbers into citations."""

    answer: str = Field(min_length=1, description="The answer in plain prose, under 250 words")
    citations: list[int] = Field(
        default_factory=list,
        description="Numbers of the passages the answer rests on; empty if none apply",
    )
    next_task: str | None = Field(
        default=None, description="Id of the stage task the learner should do next, or null"
    )
    confidence: float = Field(ge=0, le=1, description="How well the passages support this answer")


class TutorAnswer(BaseModel):
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    next_task: str | None = None
    confidence: float
    passages: int = Field(default=0, description="How many passages the model was shown")
    cached: Literal["exact", "semantic"] | None = Field(
        default=None, description="Set when the answer came from a cache, not the model"
    )
    grounding: list[Passage] = Field(
        default_factory=list,
        exclude=True,
        description="The passages the model read; for the judge, never serialised",
    )


class Hint(BaseModel):
    """What the coach node returns when a gate fails: direction, not the deliverable."""

    summary: str = Field(description="One or two sentences on why the gate failed, plain prose")
    steps: list[str] = Field(
        default_factory=list, description="At most three concrete next steps, each one sentence"
    )
    task: str | None = Field(
        default=None, description="Id of the stage task these steps belong to, or null"
    )


SYSTEM = """You are the tutor inside ai-assembler, an application that guides one experienced \
software engineer through becoming an AI engineer. You teach the current stage of a \
five-stage pipeline. You explain, compare alternatives, review the learner's thinking and \
give hints. You never write the deliverable of a task for the learner: if asked for the \
code of a task, explain the approach and the pitfalls instead and say that writing it is \
the point. Ground your answer in the numbered passages below and cite the passages you \
draw on by number. Say plainly when the passages do not cover something. Use ordinary \
prose, no headers, no bullet lists unless listing parallel items. Keep the answer under \
250 words and make each point once.

# Stage {number}: {title}

{summary}

## Tasks in this stage
{tasks}

## Passages
{passages}
"""

EXPLAIN = """Explain the concept "{concept}" to the learner in the context of stage {number}, \
{title}. Say what it is, why it matters in an AI system, and what the alternative choices are \
and when you would pick each. About 200 words, plain prose, no headers."""


COACH = """The learner ran the gate for stage {number}, {title}, against their project and \
these checks failed:

{failures}

Say why each failed in the learner's terms, then give at most three concrete next steps that \
move the gate toward passing. Point at the stage task the steps belong to. Do not write the \
code or the files for them."""


class Tutor:
    def __init__(
        self,
        providers: dict[str, Provider],
        default_provider: str,
        curriculum: Curriculum,
        lessons_root: Path,
        ledger: UsageLedger,
        max_attempts: int = 3,
        retriever: Retriever | None = None,
        passages: int = 6,
    ) -> None:
        self._providers = providers
        self._default = default_provider
        self._curriculum = curriculum
        self._lessons_root = lessons_root
        self._ledger = ledger
        self._max_attempts = max_attempts
        self.retriever = retriever  # set by the service once the index exists
        self._k = passages

    def provider(self, name: str | None) -> Provider:
        key = name or self._default
        if key not in self._providers:
            raise KeyError(f"no provider {key}; available: {', '.join(self._providers)}")
        return self._providers[key]

    # ---- grounding -----------------------------------------------------------------

    def _lesson_passages(self, stage: Stage) -> list[Passage]:
        """The stage's own lesson, section by section, when the corpus has nothing."""
        try:
            lesson = read_lesson(stage, self._lessons_root)
        except FileNotFoundError:
            lesson = "(The lesson for this stage is not written yet.)"
        doc = Document(id="lesson", path=str(stage.lesson), title=stage.title, digest="")
        parents = [c for c in chunk_document(doc, lesson) if c.parent_id is None]
        return [
            Passage(
                ref=i,
                source=doc.path,
                heading=p.heading,
                text=p.text[:PASSAGE_CHARS],
                snippet=p.text[:SNIPPET_CHARS],
            )
            for i, p in enumerate(parents, start=1)
        ]

    async def ground(
        self, stage: Stage, query: str, vector: list[float] | None = None
    ) -> list[Passage]:
        if self.retriever is not None:
            try:
                hits = await self.retriever.search(query, k=self._k, vector=vector)
            except Exception as e:  # noqa: BLE001 — retrieval failing must not block an answer
                logger.error("retrieval failed, grounding on the lesson: %s", e)
                hits = []
            if hits:
                return [
                    Passage(
                        ref=i,
                        source=h.source,
                        heading=h.heading,
                        text=h.parent[:PASSAGE_CHARS],
                        snippet=h.text[:SNIPPET_CHARS],
                    )
                    for i, h in enumerate(hits, start=1)
                ]
        return self._lesson_passages(stage)

    def system_prompt(self, stage: Stage, passages: list[Passage]) -> str:
        tasks = "\n".join(f"- {t.id}: {t.title} → {t.deliverable}" for t in stage.tasks)
        listing = (
            "\n\n".join(
                f"[{p.ref}] {Path(p.source).name} § {p.heading}\n{p.text}" for p in passages
            )
            or "(No passages were found for this question.)"
        )
        return SYSTEM.format(
            number=stage.number,
            title=stage.title,
            summary=stage.summary,
            tasks=tasks,
            passages=listing,
        )

    @staticmethod
    def _cite(refs: list[int], passages: list[Passage]) -> list[Citation]:
        by_ref = {p.ref: p for p in passages}
        seen: set[int] = set()
        citations = []
        for ref in refs:
            if ref in by_ref and ref not in seen:
                seen.add(ref)
                p = by_ref[ref]
                citations.append(
                    Citation(ref=ref, source=p.source, heading=p.heading, text=p.snippet)
                )
        return citations

    # ---- calls ---------------------------------------------------------------------

    async def ask(
        self,
        stage: Stage,
        question: str,
        provider: str | None = None,
        vector: list[float] | None = None,
    ) -> TutorAnswer:
        passages = await self.ground(stage, question, vector)
        result = await structured(
            self.provider(provider),
            question,
            TutorDraft,
            system=self.system_prompt(stage, passages),
            purpose="tutor.ask",
            max_attempts=self._max_attempts,
            on_usage=self._ledger.record,
        )
        draft = result.value
        valid_ids = {t.id for t in stage.tasks}
        return TutorAnswer(
            answer=draft.answer,
            citations=self._cite(draft.citations, passages),
            next_task=draft.next_task if draft.next_task in valid_ids else None,
            confidence=draft.confidence,
            passages=len(passages),
            grounding=passages,
        )

    async def coach(
        self, stage: Stage, failures: list[tuple[str, str]], provider: str | None = None
    ) -> Hint:
        """A typed hint for a failed gate. `failures` are (description, detail) pairs."""
        text = "\n".join(
            f"- {description}\n  {detail[-600:] if detail else '(no output)'}"
            for description, detail in failures
        )
        passages = await self.ground(stage, " ".join(d for d, _ in failures))
        result = await structured(
            self.provider(provider),
            COACH.format(number=stage.number, title=stage.title, failures=text),
            Hint,
            system=self.system_prompt(stage, passages),
            purpose="tutor.coach",
            max_attempts=self._max_attempts,
            on_usage=self._ledger.record,
        )
        hint = result.value
        if hint.task not in {t.id for t in stage.tasks}:
            hint.task = None
        hint.steps = hint.steps[:3]
        return hint

    async def explain(self, stage: Stage, concept: str, provider: str | None = None):
        """Streams the explanation text; records usage when the stream ends."""
        passages = await self.ground(stage, concept)
        prompt = EXPLAIN.format(concept=concept, number=stage.number, title=stage.title)
        async for part in self.provider(provider).stream(
            prompt, system=self.system_prompt(stage, passages), purpose="tutor.explain"
        ):
            if isinstance(part, str):
                yield part
            else:
                await self._ledger.record(part)
