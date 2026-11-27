"""Stages, tasks and gate checks, loaded from curriculum/stages.yaml.

Stages are data so that the curriculum can change without a code change, and so the
PWA, the CLI and the MCP server all read one source. See docs/design.md §3.1.
"""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator


class Task(BaseModel):
    id: str
    title: str
    teaches: list[str] = Field(default_factory=list)
    deliverable: str
    description: str = ""


class GateCheck(BaseModel):
    """One deterministic check run against the target project.

    - path_exists: `path` exists relative to the project root.
    - command: `run` exits 0 in the project root.
    - eval_threshold: (stage 5) metric from `suite` is at least `min`.
    """

    kind: Literal["path_exists", "command", "eval_threshold"]
    path: str | None = None
    run: str | None = None
    suite: str | None = None
    metric: str | None = None
    min: float | None = None

    @model_validator(mode="after")
    def _fields_match_kind(self) -> "GateCheck":
        required = {
            "path_exists": ["path"],
            "command": ["run"],
            "eval_threshold": ["suite", "metric", "min"],
        }[self.kind]
        missing = [name for name in required if getattr(self, name) is None]
        if missing:
            raise ValueError(f"{self.kind} check needs {', '.join(missing)}")
        return self

    def describe(self) -> str:
        match self.kind:
            case "path_exists":
                return f"{self.path} exists"
            case "command":
                return f"`{self.run}` succeeds"
            case _:
                return f"{self.metric} >= {self.min} on {self.suite}"


class Stage(BaseModel):
    id: str
    title: str
    summary: str
    lesson: str
    concepts: list[str] = Field(default_factory=list)
    tasks: list[Task] = Field(default_factory=list)
    gate: list[GateCheck] = Field(default_factory=list)

    @property
    def number(self) -> int:
        return int(self.id.split("-", 1)[0])


class StageSummary(BaseModel):
    """What a list of stages shows: enough to pick one, not the whole lesson plan."""

    id: str
    title: str
    summary: str
    concepts: list[str]
    task_count: int
    gate_count: int

    @classmethod
    def of(cls, stage: Stage) -> "StageSummary":
        return cls(
            id=stage.id,
            title=stage.title,
            summary=stage.summary,
            concepts=stage.concepts,
            task_count=len(stage.tasks),
            gate_count=len(stage.gate),
        )


class Curriculum(BaseModel):
    stages: list[Stage]

    @model_validator(mode="after")
    def _ordered_and_unique(self) -> "Curriculum":
        ids = [s.id for s in self.stages]
        if len(set(ids)) != len(ids):
            raise ValueError("stage ids must be unique")
        numbers = [s.number for s in self.stages]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f"stages must be numbered 1..n in order, got {numbers}")
        return self

    def get(self, stage_id: str) -> Stage | None:
        return next((s for s in self.stages if s.id == stage_id), None)

    def after(self, stage_id: str) -> Stage | None:
        """The stage that opens when `stage_id`'s gate passes."""
        for current, following in zip(self.stages, self.stages[1:], strict=False):
            if current.id == stage_id:
                return following
        return None


def load_curriculum(path: Path) -> Curriculum:
    with path.open() as f:
        data = yaml.safe_load(f)
    return Curriculum.model_validate(data)


def read_lesson(stage: Stage, root: Path) -> str:
    return (root / stage.lesson).read_text()
