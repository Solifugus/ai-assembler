"""The MCP server: the assembler's operations as tools for any agent.

Tools call the service layer in-process, the same functions the HTTP routes call.
Served two ways: `assembler mcp` speaks stdio for an editor or agent on this machine;
the web service mounts the same server at `/mcp` over streamable HTTP. Every tool has a
typed input (its signature) and a typed output (its return annotation), and every tool
is idempotent or, like `run_pipeline`, safe to repeat. See docs/design.md §5.1.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from assembler import __version__
from assembler.evals import EvalRun, GateReport
from assembler.models.ledger import UsageReport
from assembler.observability import Trace
from assembler.pipeline.gates import GateResult
from assembler.pipeline.graph import RunHistory, RunStatus
from assembler.pipeline.projects import Project, ProjectCreate
from assembler.pipeline.scaffold import ScaffoldReport
from assembler.pipeline.stages import Stage, StageSummary
from assembler.retrieval import CorpusStatus, Hit, IngestReport
from assembler.service import Assembler, OperationsReport
from assembler.tutor import TutorAnswer

INSTRUCTIONS = """ai-assembler guides an AI-engineering project through five stages, each with \
a lesson, tasks and an automated gate. Use list_stages and get_stage to see the curriculum, \
read_lesson for the teaching text, create_project to register a repository, run_gate to check \
one stage, run_pipeline to run the current gate and open the next stage (it pauses at each \
opened stage; call it again to continue), pipeline_status for where a run stands, \
ask_tutor for a grounded, typed answer about a stage, and search_corpus for the passages \
of the lessons, design document and notes that match a query (ingest_corpus re-reads \
them). run_evals scores the tutor on the golden set and eval_gate compares the latest \
run with the thresholds and the baseline; operations reports cost, latency and \
availability against the budgets and traces shows recent requests span by span. The \
tutor never writes a task's deliverable; the learner does."""


def build_mcp_server(assembler: Assembler, *, own_lifecycle: bool) -> MCPServer:
    """`own_lifecycle` starts and stops the assembler with the server (stdio); the web
    service passes False because its own lifespan does that."""

    @asynccontextmanager
    async def lifespan(_: MCPServer) -> AsyncIterator[dict]:
        await assembler.start()
        try:
            yield {}
        finally:
            await assembler.stop()

    server = MCPServer(
        "ai-assembler",
        instructions=INSTRUCTIONS,
        version=__version__,
        lifespan=lifespan if own_lifecycle else None,
    )

    @server.tool(description="The five stages with task and gate counts.")
    async def list_stages() -> list[StageSummary]:
        return [StageSummary.of(s) for s in assembler.curriculum.stages]

    @server.tool(description="One stage in full: summary, concepts, tasks and gate checks.")
    async def get_stage(stage_id: str) -> Stage:
        return assembler.stage(stage_id)

    @server.tool(description="The lesson text (markdown) for a stage.")
    async def read_lesson(stage_id: str) -> str:
        return assembler.lesson(assembler.stage(stage_id))

    @server.tool(description="Projects the assembler is guiding, with their current stage.")
    async def list_projects() -> list[Project]:
        return await assembler.store.list()

    @server.tool(description="Register a project repository; it starts at stage 1.")
    async def create_project(name: str, root: str, package: str | None = None) -> Project:
        return await assembler.create_project(
            ProjectCreate(name=name, root=Path(root), package=package)
        )

    @server.tool(
        description="Write a stage's task skeletons (docstrings, signatures, failing tests) "
        "into the project; existing files are kept. Default: its current stage."
    )
    async def scaffold_stage(project_id: str, stage_id: str | None = None) -> ScaffoldReport:
        project = await assembler.project(project_id)
        return await assembler.scaffold(project, assembler.stage(stage_id or project.current_stage))

    @server.tool(description="Run one stage's gate against a project (default: its current stage).")
    async def run_gate(project_id: str, stage_id: str | None = None) -> GateResult:
        project = await assembler.project(project_id)
        return await assembler.run_gate(project, assembler.stage(stage_id or project.current_stage))

    @server.tool(
        description="Start or resume the project's pipeline run: checks the current gate, "
        "opens the next stage and pauses. Repeat to continue."
    )
    async def run_pipeline(project_id: str) -> RunStatus:
        project = await assembler.project(project_id)
        return await assembler.run_pipeline(project)

    @server.tool(description="Where a project's pipeline run stands, with its checkpoint history.")
    async def pipeline_status(project_id: str) -> RunHistory:
        await assembler.project(project_id)
        assert assembler.runner is not None
        return await assembler.runner.history(project_id)

    @server.tool(description="Ask the tutor about a stage; the answer cites the lesson.")
    async def ask_tutor(stage_id: str, question: str, provider: str | None = None) -> TutorAnswer:
        return await assembler.ask(assembler.stage(stage_id), question, provider)

    @server.tool(
        description="Hybrid search over the lessons, design document and notes: the top "
        "passages with the rank each pass (lexical, dense) gave them."
    )
    async def search_corpus(query: str, k: int = 6) -> list[Hit]:
        return await assembler.search(query, k=max(1, min(k, 50)))

    @server.tool(description="Re-read the corpus into the index; unchanged documents are skipped.")
    async def ingest_corpus() -> IngestReport:
        return await assembler.ingest()

    @server.tool(description="What the corpus index holds: documents, chunks, embedded chunks.")
    async def corpus_status() -> CorpusStatus:
        return await assembler.corpus()

    @server.tool(description="Model usage so far: calls, tokens and cost by model.")
    async def usage() -> UsageReport:
        return assembler.ledger.report()

    @server.tool(
        description="Run the evaluation suite: every golden question through the tutor "
        "(cache off), scored by the deterministic, semantic and judge layers, plus the "
        "retrieval set. Slow. layers: comma-separated subset, default all."
    )
    async def run_evals(
        provider: str | None = None, layers: str | None = None, judge: str | None = None
    ) -> EvalRun:
        chosen = [layer.strip() for layer in layers.split(",")] if layers else None
        return await assembler.evals.run(
            provider, chosen or ("deterministic", "semantic", "judge", "retrieval"), judge
        )

    @server.tool(
        description="The evaluation gate on a run (default: the latest): each metric against "
        "its threshold and the baseline."
    )
    async def eval_gate(run: str | None = None) -> GateReport:
        return assembler.evals.gate(run)

    @server.tool(
        description="Cost per question, latency percentiles and availability against the budgets."
    )
    async def operations() -> OperationsReport:
        return assembler.operations()

    @server.tool(description="Recent traces, newest first, each a tree of timed spans.")
    async def traces(limit: int = 10) -> list[Trace]:
        return assembler.traces(max(1, min(limit, 200)))

    return server
