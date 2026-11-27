"""Projects and their stage state, behind one `ProjectStore` protocol.

Two implementations: `MemoryProjectStore` for tests and for running without a
database, and `PostgresProjectStore` on the tables in `migrations/001_projects.sql`.
Both advance a project's stage the same way, through `advanced_stage`, so the rule
lives once. See docs/design.md §5.1.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel, Field

from assembler.db import Database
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


def new_project(data: ProjectCreate, curriculum: Curriculum) -> Project:
    return Project(
        id=uuid4().hex[:8],
        name=data.name,
        root=data.root,
        package=data.package or package_name(data.name),
        current_stage=curriculum.stages[0].id,
        created=datetime.now(UTC),
    )


def advanced_stage(curriculum: Curriculum, project: Project, result: GateResult) -> str:
    """The stage the project is at after `result`: the next one if the current gate passed."""
    if result.passed and result.stage == project.current_stage:
        following = curriculum.after(result.stage)
        if following is not None:
            return following.id
    return project.current_stage


class ProjectStore(Protocol):
    async def list(self) -> list[Project]: ...
    async def get(self, project_id: str) -> Project | None: ...
    async def by_root(self, root: Path) -> Project | None: ...
    async def create(self, data: ProjectCreate) -> Project: ...
    async def record_gate(self, project: Project, result: GateResult) -> Project: ...


class MemoryProjectStore:
    def __init__(self, curriculum: Curriculum) -> None:
        self._curriculum = curriculum
        self._projects: dict[str, Project] = {}

    async def list(self) -> list[Project]:
        return sorted(self._projects.values(), key=lambda p: p.created)

    async def get(self, project_id: str) -> Project | None:
        return self._projects.get(project_id)

    async def by_root(self, root: Path) -> Project | None:
        return next((p for p in self._projects.values() if p.root == root), None)

    async def create(self, data: ProjectCreate) -> Project:
        project = new_project(data, self._curriculum)
        self._projects[project.id] = project
        return project

    async def record_gate(self, project: Project, result: GateResult) -> Project:
        project.gates[result.stage] = result
        project.current_stage = advanced_stage(self._curriculum, project, result)
        return project


class PostgresProjectStore:
    def __init__(self, db: Database, curriculum: Curriculum) -> None:
        self._db = db
        self._curriculum = curriculum

    @staticmethod
    def _project(row: dict, gates: list[dict]) -> Project:
        return Project(
            id=row["id"],
            name=row["name"],
            root=Path(row["root"]),
            package=row["package"],
            current_stage=row["current_stage"],
            created=row["created"],
            gates={g["stage"]: GateResult(stage=g["stage"], checks=g["checks"]) for g in gates},
        )

    async def _gates(self, conn, project_ids: list[str]) -> dict[str, list[dict]]:
        """The latest gate result per stage for each project; one query for all of them."""
        if not project_ids:
            return {}
        rows = await (
            await conn.execute(
                "SELECT DISTINCT ON (project_id, stage) project_id, stage, checks "
                "FROM gate_results WHERE project_id = ANY(%s) "
                "ORDER BY project_id, stage, time DESC",
                (project_ids,),
            )
        ).fetchall()
        by_project: dict[str, list[dict]] = {pid: [] for pid in project_ids}
        for r in rows:
            by_project[r["project_id"]].append(r)
        return by_project

    async def list(self) -> list[Project]:
        async with self._db.connection() as conn:
            rows = await (await conn.execute("SELECT * FROM projects ORDER BY created")).fetchall()
            gates = await self._gates(conn, [r["id"] for r in rows])
        return [self._project(r, gates[r["id"]]) for r in rows]

    async def get(self, project_id: str) -> Project | None:
        async with self._db.connection() as conn:
            row = await (
                await conn.execute("SELECT * FROM projects WHERE id = %s", (project_id,))
            ).fetchone()
            if row is None:
                return None
            gates = await self._gates(conn, [project_id])
        return self._project(row, gates[project_id])

    async def by_root(self, root: Path) -> Project | None:
        async with self._db.connection() as conn:
            row = await (
                await conn.execute("SELECT id FROM projects WHERE root = %s", (str(root),))
            ).fetchone()
        return await self.get(row["id"]) if row else None

    async def create(self, data: ProjectCreate) -> Project:
        project = new_project(data, self._curriculum)
        async with self._db.connection() as conn:
            await conn.execute(
                "INSERT INTO projects (id, name, root, package, current_stage, created) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (
                    project.id,
                    project.name,
                    str(project.root),
                    project.package,
                    project.current_stage,
                    project.created,
                ),
            )
        return project

    async def record_gate(self, project: Project, result: GateResult) -> Project:
        project.gates[result.stage] = result
        project.current_stage = advanced_stage(self._curriculum, project, result)
        async with self._db.connection() as conn, conn.transaction():
            await conn.execute(
                "INSERT INTO gate_results (project_id, stage, passed, checks) "
                "VALUES (%s, %s, %s, %s::jsonb)",
                (
                    project.id,
                    result.stage,
                    result.passed,
                    json.dumps([c.model_dump() for c in result.checks]),
                ),
            )
            await conn.execute(
                "UPDATE projects SET current_stage = %s WHERE id = %s",
                (project.current_stage, project.id),
            )
        return project
