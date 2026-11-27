"""The tutor answers questions about the current stage with a typed response.

Grounding in this iteration is the whole lesson placed in the system prompt, which a
lesson's size allows (a few thousand tokens). Iteration 3 replaces that with
retrieval over chunks, so the tutor can draw on every lesson and the user's notes
without paying for all of them on every question. The tutor explains, reviews and
hints; it does not write a task's deliverable.
"""

from pathlib import Path

from pydantic import BaseModel, Field

from assembler.models.ledger import UsageLedger
from assembler.models.provider import Provider
from assembler.models.structured import structured
from assembler.pipeline.stages import Curriculum, Stage, read_lesson


class TutorQuestion(BaseModel):
    stage: str
    question: str = Field(min_length=1, max_length=4000)
    provider: str | None = None


class LessonPassage(BaseModel):
    stage: str = Field(description="Stage id the passage comes from")
    heading: str = Field(description="The lesson heading the passage sits under, copied exactly")
    text: str = Field(description="A short quotation from the lesson, at most two sentences")


class TutorAnswer(BaseModel):
    answer: str = Field(description="The answer in plain prose, under 250 words")
    citations: list[LessonPassage] = Field(
        default_factory=list, description="Lesson passages the answer rests on; empty if none apply"
    )
    next_task: str | None = Field(
        default=None, description="Id of the stage task the learner should do next, or null"
    )
    confidence: float = Field(ge=0, le=1, description="How well the lesson supports this answer")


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
the point. Ground your answer in the lesson below, cite the headings you draw on exactly as \
written, and say plainly when the lesson does not cover something. Use ordinary prose, no \
headers, no bullet lists unless listing parallel items.

# Stage {number}: {title}

{summary}

## Tasks in this stage
{tasks}

## Lesson
{lesson}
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
    ) -> None:
        self._providers = providers
        self._default = default_provider
        self._curriculum = curriculum
        self._lessons_root = lessons_root
        self._ledger = ledger
        self._max_attempts = max_attempts

    def provider(self, name: str | None) -> Provider:
        key = name or self._default
        if key not in self._providers:
            raise KeyError(f"no provider {key}; available: {', '.join(self._providers)}")
        return self._providers[key]

    def system_prompt(self, stage: Stage) -> str:
        try:
            lesson = read_lesson(stage, self._lessons_root)
        except FileNotFoundError:
            lesson = "(The lesson for this stage is not written yet.)"
        tasks = "\n".join(f"- {t.id}: {t.title} → {t.deliverable}" for t in stage.tasks)
        return SYSTEM.format(
            number=stage.number,
            title=stage.title,
            summary=stage.summary,
            tasks=tasks,
            lesson=lesson,
        )

    async def ask(self, stage: Stage, question: str, provider: str | None = None) -> TutorAnswer:
        result = await structured(
            self.provider(provider),
            question,
            TutorAnswer,
            system=self.system_prompt(stage),
            purpose="tutor.ask",
            max_attempts=self._max_attempts,
            on_usage=self._ledger.record,
        )
        answer = result.value
        valid_ids = {t.id for t in stage.tasks}
        if answer.next_task not in valid_ids:
            answer.next_task = None
        return answer

    async def coach(
        self, stage: Stage, failures: list[tuple[str, str]], provider: str | None = None
    ) -> Hint:
        """A typed hint for a failed gate. `failures` are (description, detail) pairs."""
        text = "\n".join(
            f"- {description}\n  {detail[-600:] if detail else '(no output)'}"
            for description, detail in failures
        )
        result = await structured(
            self.provider(provider),
            COACH.format(number=stage.number, title=stage.title, failures=text),
            Hint,
            system=self.system_prompt(stage),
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
        prompt = EXPLAIN.format(concept=concept, number=stage.number, title=stage.title)
        async for part in self.provider(provider).stream(
            prompt, system=self.system_prompt(stage), purpose="tutor.explain"
        ):
            if isinstance(part, str):
                yield part
            else:
                await self._ledger.record(part)
