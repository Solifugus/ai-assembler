"""The FastAPI application."""

import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from assembler import __version__, log
from assembler.api.events import Event, EventBus
from assembler.models import Provider, ProviderError, Usage, build_providers
from assembler.models.ledger import UsageLedger, UsageReport
from assembler.models.structured import StructuredFailure
from assembler.pipeline.gates import CheckResult, GateResult, run_gate
from assembler.pipeline.projects import Project, ProjectCreate, ProjectStore
from assembler.pipeline.stages import Stage, load_curriculum, read_lesson
from assembler.settings import Settings, get_settings
from assembler.tutor import Tutor, TutorAnswer, TutorQuestion

logger = log.get(__name__)


class Health(BaseModel):
    status: str = "ok"
    version: str = __version__
    stages: int
    subscribers: int


class ModelInfo(BaseModel):
    name: str
    model: str
    default: bool


class StageSummary(BaseModel):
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


def create_app(
    settings: Settings | None = None, providers: dict[str, Provider] | None = None
) -> FastAPI:
    settings = settings or get_settings()
    curriculum = load_curriculum(settings.curriculum)
    bus = EventBus()
    store = ProjectStore(curriculum)
    providers = providers if providers is not None else build_providers(settings)

    async def on_usage(usage: Usage) -> None:
        await bus.publish(Event(type="model.usage", payload=usage.model_dump(mode="json")))

    ledger = UsageLedger(on_usage)
    default_provider = (
        settings.default_provider
        if settings.default_provider in providers
        else next(iter(providers))
    )
    tutor = Tutor(
        providers,
        default_provider,
        curriculum,
        settings.lessons_root,
        ledger,
        max_attempts=settings.structured_max_attempts,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info("assembler %s starting with %d stages", __version__, len(curriculum.stages))
        yield
        logger.info("assembler stopping")

    app = FastAPI(title="ai-assembler", version=__version__, lifespan=lifespan)
    app.state.curriculum = curriculum
    app.state.bus = bus
    app.state.store = store
    app.state.settings = settings
    app.state.ledger = ledger
    app.state.tutor = tutor

    def stage_or_404(stage_id: str) -> Stage:
        stage = curriculum.get(stage_id)
        if stage is None:
            raise HTTPException(404, f"no stage {stage_id}")
        return stage

    def project_or_404(project_id: str) -> Project:
        project = store.get(project_id)
        if project is None:
            raise HTTPException(404, f"no project {project_id}")
        return project

    @app.get("/health", response_model=Health)
    async def health() -> Health:
        return Health(stages=len(curriculum.stages), subscribers=bus.subscriber_count)

    @app.get("/api/stages", response_model=list[StageSummary])
    async def list_stages() -> list[StageSummary]:
        return [StageSummary.of(s) for s in curriculum.stages]

    @app.get("/api/stages/{stage_id}", response_model=Stage)
    async def get_stage(stage_id: str) -> Stage:
        return stage_or_404(stage_id)

    @app.get("/api/stages/{stage_id}/lesson", response_class=PlainTextResponse)
    async def get_lesson(stage_id: str) -> str:
        stage = stage_or_404(stage_id)
        try:
            return read_lesson(stage, settings.lessons_root)
        except FileNotFoundError:
            raise HTTPException(404, f"lesson for {stage_id} is not written yet") from None

    @app.get("/api/projects", response_model=list[Project])
    async def list_projects() -> list[Project]:
        return store.list()

    @app.post("/api/projects", response_model=Project, status_code=201)
    async def create_project(data: ProjectCreate) -> Project:
        if not data.root.is_dir():
            raise HTTPException(400, f"{data.root} is not a directory")
        project = store.create(data)
        await bus.publish(
            Event(type="project.created", project=project.id, payload={"name": project.name})
        )
        return project

    @app.get("/api/projects/{project_id}", response_model=Project)
    async def get_project(project_id: str) -> Project:
        return project_or_404(project_id)

    @app.post("/api/projects/{project_id}/gate", response_model=GateResult)
    async def run_project_gate(project_id: str, stage_id: str | None = None) -> GateResult:
        project = project_or_404(project_id)
        stage = stage_or_404(stage_id or project.current_stage)

        async def publish(check: CheckResult) -> None:
            await bus.publish(
                Event(
                    type="gate.check",
                    project=project.id,
                    stage=stage.id,
                    payload=check.model_dump(),
                )
            )

        await bus.publish(Event(type="gate.started", project=project.id, stage=stage.id))
        result = await run_gate(stage, project.root, publish, package=project.package)
        store.record_gate(project, result)
        await bus.publish(
            Event(
                type="gate.finished",
                project=project.id,
                stage=stage.id,
                payload={"passed": result.passed, "current_stage": project.current_stage},
            )
        )
        return result

    @app.get("/api/models", response_model=list[ModelInfo])
    async def list_models() -> list[ModelInfo]:
        return [
            ModelInfo(name=name, model=p.model, default=(name == default_provider))
            for name, p in providers.items()
        ]

    @app.get("/api/usage", response_model=UsageReport)
    async def usage_report() -> UsageReport:
        return ledger.report()

    @app.post("/api/tutor/ask", response_model=TutorAnswer)
    async def tutor_ask(q: TutorQuestion) -> TutorAnswer:
        stage = stage_or_404(q.stage)
        try:
            tutor.provider(q.provider)
        except KeyError as e:
            raise HTTPException(400, str(e)) from None
        await bus.publish(
            Event(type="tutor.asked", stage=stage.id, payload={"question": q.question})
        )
        try:
            answer = await tutor.ask(stage, q.question, q.provider)
        except StructuredFailure as e:
            logger.error("tutor answer failed: %s", e)
            raise HTTPException(
                502, f"the model did not produce a valid answer in {e.attempts} attempts"
            ) from None
        except ProviderError as e:
            logger.error("tutor provider error: %s", e)
            raise HTTPException(502, str(e)) from None
        await bus.publish(
            Event(type="tutor.answered", stage=stage.id, payload={"confidence": answer.confidence})
        )
        return answer

    @app.get("/api/tutor/explain")
    async def tutor_explain(
        request: Request, stage: str, concept: str, provider: str | None = None
    ):
        """Streams an explanation of one concept as SSE `token` events, then `done`."""
        found = stage_or_404(stage)
        try:
            tutor.provider(provider)
        except KeyError as e:
            raise HTTPException(400, str(e)) from None

        async def stream():
            try:
                async for text in tutor.explain(found, concept, provider):
                    if await request.is_disconnected():
                        break
                    yield {"event": "token", "data": json.dumps({"text": text})}
                yield {"event": "done", "data": "{}"}
            except ProviderError as e:
                logger.error("explain failed: %s", e)
                yield {"event": "error", "data": json.dumps({"message": str(e)})}

        return EventSourceResponse(stream())

    @app.get("/api/events")
    async def events(request: Request, limit: int | None = None):
        """Server-sent events. `limit` closes the stream after that many events (handy for curl)."""
        queue = bus.subscribe()

        async def stream():
            sent = 0
            try:
                yield {"event": "hello", "data": Event(type="hello").model_dump_json()}
                while limit is None or sent < limit:
                    if await request.is_disconnected():
                        break
                    event = await queue.get()
                    sent += 1
                    yield {"event": event.type, "data": event.model_dump_json()}
            finally:
                bus.unsubscribe(queue)

        return EventSourceResponse(stream())

    web_dir: Path = settings.web_dir
    if web_dir.is_dir():

        @app.get("/", include_in_schema=False)
        async def index() -> FileResponse:
            return FileResponse(web_dir / "index.html")

        app.mount("/", StaticFiles(directory=web_dir), name="web")

    return app
