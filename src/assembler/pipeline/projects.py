"""Projects and their stage state.

Iteration 0 keeps projects in memory so the whole flow runs end to end; iteration 2
moves them to Postgres behind the same `ProjectStore` interface.
"""

import re
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, Field

from assembler.pipeline.gates import GateResult
from assembler.pipeline.stages import Curriculum


def package_name(name: str) -> str:
    """The Python package a project's gate paths refer to as `<project>`: 'My App' -> 'my_app'."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "project"


class ProjectCreate(BaseModel):
    name: str
    root: Path
    package: str | None = Field(
        default=None, description="Python package name; derived from name if omitted"
    )


class Project(BaseModel):
    id: str
    name: str
    root: Path
    package: str
    current_stage: str
    gates: dict[str, GateResult] = Field(default_factory=dict)
    created: datetime


class ProjectStore:
    def __init__(self, curriculum: Curriculum) -> None:
        self._curriculum = curriculum
        self._projects: dict[str, Project] = {}

    def list(self) -> list[Project]:
        return sorted(self._projects.values(), key=lambda p: p.created)

    def get(self, project_id: str) -> Project | None:
        return self._projects.get(project_id)

    def create(self, data: ProjectCreate) -> Project:
        project = Project(
            id=uuid4().hex[:8],
            name=data.name,
            root=data.root,
            package=data.package or package_name(data.name),
            current_stage=self._curriculum.stages[0].id,
            created=datetime.now(UTC),
        )
        self._projects[project.id] = project
        return project

    def record_gate(self, project: Project, result: GateResult) -> Project:
        project.gates[result.stage] = result
        if result.passed and result.stage == project.current_stage:
            following = self._curriculum.after(result.stage)
            if following is not None:
                project.current_stage = following.id
        return project
