"""The service layer: one object that owns every component.

The HTTP routes, the MCP tools and the CLI are thin shells over `Assembler`, so there
is one truth per process and each operation (create a project, run a gate, run the
pipeline, ask the tutor) is written once. See docs/design.md §5.
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import BaseModel

from assembler import __version__, log
from assembler.api.events import Event, EventBus
from assembler.db import Database
from assembler.models import Provider, Usage, build_providers
from assembler.models.ledger import UsageLedger
from assembler.pipeline.gates import CheckResult, GateResult, run_gate
from assembler.pipeline.graph import PipelineRunner
from assembler.pipeline.projects import (
    MemoryProjectStore,
    PostgresProjectStore,
    Project,
    ProjectCreate,
    ProjectStore,
)
from assembler.pipeline.stages import Curriculum, Stage, load_curriculum, read_lesson
from assembler.settings import Settings
from assembler.tutor import Tutor, TutorAnswer

logger = log.get(__name__)


class Health(BaseModel):
    status: str = "ok"
    version: str = __version__
    stages: int
    subscribers: int
    store: str
    started: datetime | None


class ModelInfo(BaseModel):
    name: str
    model: str
    default: bool


class Assembler:
    def __init__(self, settings: Settings, providers: dict[str, Provider] | None = None) -> None:
        self.settings = settings
        self.curriculum: Curriculum = load_curriculum(settings.curriculum)
        self.bus = EventBus()
        self.ledger = UsageLedger(self._on_usage)
        self.providers = providers if providers is not None else build_providers(settings)
        self.default_provider = (
            settings.default_provider
            if settings.default_provider in self.providers
            else next(iter(self.providers))
        )
        self.tutor = Tutor(
            self.providers,
            self.default_provider,
            self.curriculum,
            settings.lessons_root,
            self.ledger,
            max_attempts=settings.structured_max_attempts,
        )
        self.db: Database | None = None
        self.store: ProjectStore = MemoryProjectStore(self.curriculum)
        self.store_kind = "memory"
        self.runner: PipelineRunner | None = None
        self.started: datetime | None = None

    # ---- lifecycle -----------------------------------------------------------------

    async def start(self) -> None:
        if self.started is not None:
            return
        checkpointer: BaseCheckpointSaver = InMemorySaver()
        if self.settings.store == "postgres":
            db = Database(
                self.settings.database_url,
                self.settings.migrations_dir,
                schema=self.settings.database_schema,
            )
            try:
                await db.open()
                await db.migrate()
                saver = AsyncPostgresSaver(db.pool)
                await saver.setup()
            except Exception as e:  # noqa: BLE001 — any store failure means: run without it
                logger.error("postgres unavailable, running on the memory store: %s", e)
                await db.close()
            else:
                self.db = db
                self.store = PostgresProjectStore(db, self.curriculum)
                self.store_kind = "postgres"
                checkpointer = saver
        self.runner = PipelineRunner(
            self.curriculum, self.store, self.tutor, checkpointer, self.publish
        )
        self.started = datetime.now(UTC)
        logger.info(
            "assembler %s started: %d stages, %s store",
            __version__,
            len(self.curriculum.stages),
            self.store_kind,
        )

    async def stop(self) -> None:
        if self.db is not None:
            await self.db.close()
            self.db = None
        self.started = None
        logger.info("assembler stopped")

    # ---- events --------------------------------------------------------------------

    async def publish(
        self,
        type: str,
        *,
        project: str | None = None,
        stage: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        await self.bus.publish(
            Event(type=type, project=project, stage=stage, payload=payload or {})
        )

    async def _on_usage(self, usage: Usage) -> None:
        await self.publish("model.usage", payload=usage.model_dump(mode="json"))

    # ---- queries -------------------------------------------------------------------

    def health(self) -> Health:
        return Health(
            stages=len(self.curriculum.stages),
            subscribers=self.bus.subscriber_count,
            store=self.store_kind,
            started=self.started,
        )

    def models(self) -> list[ModelInfo]:
        return [
            ModelInfo(name=name, model=p.model, default=(name == self.default_provider))
            for name, p in self.providers.items()
        ]

    def stage(self, stage_id: str) -> Stage:
        stage = self.curriculum.get(stage_id)
        if stage is None:
            raise LookupError(f"no stage {stage_id}")
        return stage

    def lesson(self, stage: Stage) -> str:
        return read_lesson(stage, self.settings.lessons_root)

    async def project(self, project_id: str) -> Project:
        project = await self.store.get(project_id)
        if project is None:
            raise LookupError(f"no project {project_id}")
        return project

    # ---- operations ----------------------------------------------------------------

    async def create_project(self, data: ProjectCreate) -> Project:
        if not await asyncio.to_thread(Path(data.root).is_dir):
            raise ValueError(f"{data.root} is not a directory")
        project = await self.store.create(data)
        await self.publish("project.created", project=project.id, payload={"name": project.name})
        return project

    async def run_gate(self, project: Project, stage: Stage) -> GateResult:
        async def on_check(check: CheckResult) -> None:
            await self.publish(
                "gate.check", project=project.id, stage=stage.id, payload=check.model_dump()
            )

        await self.publish("gate.started", project=project.id, stage=stage.id)
        result = await run_gate(stage, project.root, on_check, package=project.package)
        await self.store.record_gate(project, result)
        await self.publish(
            "gate.finished",
            project=project.id,
            stage=stage.id,
            payload={"passed": result.passed, "current_stage": project.current_stage},
        )
        return result

    async def ask(self, stage: Stage, question: str, provider: str | None) -> TutorAnswer:
        self.tutor.provider(provider)  # KeyError for an unknown provider, before any event
        await self.publish("tutor.asked", stage=stage.id, payload={"question": question})
        answer = await self.tutor.ask(stage, question, provider)
        await self.publish(
            "tutor.answered", stage=stage.id, payload={"confidence": answer.confidence}
        )
        return answer
