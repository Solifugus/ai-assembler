"""The FastAPI application: thin routes over the service layer (`assembler.service`)."""

import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

from assembler import __version__, log
from assembler.api.events import Event
from assembler.evals import Calibration, EvalRun, GateReport, RunSummary
from assembler.mcp import build_mcp_server
from assembler.models import Provider, ProviderError
from assembler.models.ledger import UsageReport
from assembler.models.structured import StructuredFailure
from assembler.observability import Trace
from assembler.pipeline.gates import GateResult
from assembler.pipeline.graph import RunHistory, RunInProgress, RunStatus
from assembler.pipeline.projects import Project, ProjectCreate
from assembler.pipeline.scaffold import ScaffoldReport
from assembler.pipeline.stages import Stage, StageSummary
from assembler.retrieval import CorpusStatus, Hit, IngestReport
from assembler.safeguards import UpstreamError
from assembler.service import Assembler, Health, ModelInfo, OperationsReport, Readiness
from assembler.settings import Settings, get_settings
from assembler.tutor import TutorAnswer, TutorQuestion

logger = log.get(__name__)


class PathAlias:
    """ASGI middleware that serves one path as another: `/mcp` as `/mcp/`.

    A sub-application mounted at `/mcp` answers at `/mcp/`; without this the bare path
    falls through to the static files and answers 405.
    """

    def __init__(self, app, aliases: dict[str, str]) -> None:
        self.app = app
        self.aliases = aliases

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["path"] in self.aliases:
            scope = dict(scope, path=self.aliases[scope["path"]])
        await self.app(scope, receive, send)


def create_app(
    settings: Settings | None = None, providers: dict[str, Provider] | None = None
) -> FastAPI:
    settings = settings or get_settings()
    assembler = Assembler(settings, providers)
    mcp_server = build_mcp_server(assembler, own_lifecycle=False)
    mcp_app = mcp_server.streamable_http_app(streamable_http_path="/", host=settings.host)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await assembler.start()
        async with mcp_server.session_manager.run():
            yield
        await assembler.stop()

    app = FastAPI(title="ai-assembler", version=__version__, lifespan=lifespan)
    app.state.assembler = assembler
    app.add_middleware(PathAlias, aliases={"/mcp": "/mcp/"})

    def stage_or_404(stage_id: str) -> Stage:
        try:
            return assembler.stage(stage_id)
        except LookupError as e:
            raise HTTPException(404, str(e)) from None

    async def project_or_404(project_id: str) -> Project:
        try:
            return await assembler.project(project_id)
        except LookupError as e:
            raise HTTPException(404, str(e)) from None

    @app.get("/health", response_model=Health)
    async def health() -> Health:
        """Liveness, plus what the process is running on and how its defences stand."""
        await assembler.refresh_cache_stats()
        return assembler.health()

    @app.get("/ready", response_model=Readiness)
    async def ready(response: Response) -> Readiness:
        """Readiness for an orchestrator: 503 until the service has started."""
        readiness = assembler.readiness()
        if not readiness.ready:
            response.status_code = 503
        return readiness

    @app.get("/api/stages", response_model=list[StageSummary])
    async def list_stages() -> list[StageSummary]:
        return [StageSummary.of(s) for s in assembler.curriculum.stages]

    @app.get("/api/stages/{stage_id}", response_model=Stage)
    async def get_stage(stage_id: str) -> Stage:
        return stage_or_404(stage_id)

    @app.get("/api/stages/{stage_id}/lesson", response_class=PlainTextResponse)
    async def get_lesson(stage_id: str) -> str:
        stage = stage_or_404(stage_id)
        try:
            return assembler.lesson(stage)
        except FileNotFoundError:
            raise HTTPException(404, f"lesson for {stage_id} is not written yet") from None

    @app.get("/api/projects", response_model=list[Project])
    async def list_projects() -> list[Project]:
        return await assembler.store.list()

    @app.post("/api/projects", response_model=Project, status_code=201)
    async def create_project(data: ProjectCreate) -> Project:
        try:
            return await assembler.create_project(data)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/projects/{project_id}", response_model=Project)
    async def get_project(project_id: str) -> Project:
        return await project_or_404(project_id)

    @app.post("/api/projects/{project_id}/gate", response_model=GateResult)
    async def run_project_gate(project_id: str, stage_id: str | None = None) -> GateResult:
        project = await project_or_404(project_id)
        stage = stage_or_404(stage_id or project.current_stage)
        return await assembler.run_gate(project, stage)

    @app.post("/api/projects/{project_id}/scaffold", response_model=ScaffoldReport)
    async def scaffold_stage(project_id: str, stage_id: str | None = None) -> ScaffoldReport:
        """Writes the stage's task skeletons into the project; files already there are kept."""
        project = await project_or_404(project_id)
        stage = stage_or_404(stage_id or project.current_stage)
        return await assembler.scaffold(project, stage)

    @app.post("/api/projects/{project_id}/run", response_model=RunStatus)
    async def run_pipeline(project_id: str) -> RunStatus:
        """Starts the project's pipeline run, or resumes it from its checkpoint."""
        project = await project_or_404(project_id)
        try:
            return await assembler.run_pipeline(project)
        except RunInProgress as e:
            raise HTTPException(409, str(e)) from None

    @app.get("/api/projects/{project_id}/run", response_model=RunHistory)
    async def pipeline_status(project_id: str) -> RunHistory:
        await project_or_404(project_id)
        assert assembler.runner is not None
        return await assembler.runner.history(project_id)

    @app.get("/api/corpus", response_model=CorpusStatus)
    async def corpus_status() -> CorpusStatus:
        return await assembler.corpus()

    @app.post("/api/corpus/ingest", response_model=IngestReport)
    async def corpus_ingest() -> IngestReport:
        """Re-reads the corpus; unchanged documents are skipped by digest."""
        return await assembler.ingest()

    @app.get("/api/search", response_model=list[Hit])
    async def search(q: str, k: int = 6) -> list[Hit]:
        """Two-pass hybrid search; each hit shows the rank each pass gave it."""
        if not q.strip():
            raise HTTPException(400, "q is empty")
        return await assembler.search(q, k=max(1, min(k, 50)))

    @app.get("/api/models", response_model=list[ModelInfo])
    async def list_models() -> list[ModelInfo]:
        return assembler.models()

    @app.get("/api/traces", response_model=list[Trace])
    async def traces(limit: int = 20) -> list[Trace]:
        """The most recent traces, newest first, each as a tree of spans."""
        return assembler.traces(max(1, min(limit, 200)))

    @app.get("/api/operations", response_model=OperationsReport)
    async def operations() -> OperationsReport:
        """Cost per question, latency percentiles and availability against the budgets."""
        return assembler.operations()

    @app.get("/api/evals/runs", response_model=list[RunSummary])
    async def eval_runs() -> list[RunSummary]:
        return assembler.evals.runs()

    @app.post("/api/evals/run", response_model=EvalRun)
    async def eval_run(
        provider: str | None = None, layers: str | None = None, judge: str | None = None
    ) -> EvalRun:
        """Runs the golden set through the tutor (cache off) and scores it. Slow: one model
        call per item per layer."""
        chosen = [layer.strip() for layer in layers.split(",")] if layers else None
        try:
            return await assembler.evals.run(
                provider, chosen or ("deterministic", "semantic", "judge", "retrieval"), judge
            )
        except (KeyError, ValueError) as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/evals/gate", response_model=GateReport)
    async def eval_gate(run: str | None = None) -> GateReport:
        try:
            return assembler.evals.gate(run)
        except LookupError as e:
            raise HTTPException(404, str(e)) from None

    @app.get("/api/evals/calibration", response_model=Calibration)
    async def eval_calibration(run: str | None = None) -> Calibration:
        try:
            return assembler.evals.calibrate(run)
        except LookupError as e:
            raise HTTPException(404, str(e)) from None

    @app.get("/api/usage", response_model=UsageReport)
    async def usage_report() -> UsageReport:
        return assembler.ledger.report()

    @app.post("/api/tutor/ask", response_model=TutorAnswer)
    async def tutor_ask(q: TutorQuestion) -> TutorAnswer:
        stage = stage_or_404(q.stage)
        try:
            return await assembler.ask(stage, q.question, q.provider)
        except KeyError as e:
            raise HTTPException(400, str(e)) from None
        except StructuredFailure as e:
            logger.error("tutor answer failed: %s", e)
            raise HTTPException(
                502, f"the model did not produce a valid answer in {e.attempts} attempts"
            ) from None
        except UpstreamError as e:
            logger.error("tutor upstream unavailable: %s", e)
            raise HTTPException(503, str(e)) from None
        except ProviderError as e:
            logger.error("tutor provider error: %s", e)
            raise HTTPException(502, str(e)) from None

    @app.get("/api/tutor/explain")
    async def tutor_explain(
        request: Request, stage: str, concept: str, provider: str | None = None
    ):
        """Streams an explanation of one concept as SSE `token` events, then `done`."""
        found = stage_or_404(stage)
        try:
            assembler.tutor.provider(provider)
        except KeyError as e:
            raise HTTPException(400, str(e)) from None

        async def stream():
            try:
                async for text in assembler.explain(found, concept, provider):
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
        bus = assembler.bus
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

    # The MCP server over streamable HTTP, before the static files claim "/".
    app.mount("/mcp", mcp_app, name="mcp")

    web_dir: Path = settings.web_dir
    if web_dir.is_dir():

        @app.get("/", include_in_schema=False)
        async def index() -> FileResponse:
            return FileResponse(web_dir / "index.html")

        app.mount("/", StaticFiles(directory=web_dir), name="web")

    return app
