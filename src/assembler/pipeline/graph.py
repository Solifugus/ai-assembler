"""The guided pipeline as a LangGraph graph.

One thread per project, three nodes. `gate` runs the current stage's gate and records
it; on failure `coach` asks the tutor for a typed hint and the run ends; on success
`advance` opens the next stage and interrupts, which persists a checkpoint and pauses
the run until the next call resumes it, in this process or a later one.

The project tables are the record; the checkpoint is the run (docs/design.md §5.3).
The code before an `interrupt()` runs again on resume, so `advance` does nothing but
compute before it pauses: that is the idempotency rule every interrupting node obeys.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from assembler import log
from assembler.models.provider import ProviderError
from assembler.models.structured import StructuredFailure
from assembler.pipeline.gates import CheckResult, GateResult, run_gate
from assembler.pipeline.projects import Project, ProjectStore
from assembler.pipeline.stages import Curriculum
from assembler.tutor import Hint, Tutor

logger = log.get(__name__)

# publish(type, project=..., stage=..., payload=...) — the service turns it into an Event.
Publish = Callable[..., Awaitable[None]]


class PipelineState(TypedDict, total=False):
    project_id: str
    stage_id: str
    gate: dict[str, Any] | None
    hint: dict[str, Any] | None
    passed: list[str]
    iterations: int
    outcome: Literal["running", "failed", "complete"]


class RunStatus(BaseModel):
    project_id: str
    outcome: Literal["idle", "running", "paused", "failed", "complete"]
    stage_id: str | None = Field(default=None, description="Stage whose gate ran or runs next")
    opened: str | None = Field(default=None, description="Stage opened at the pause, if paused")
    gate: GateResult | None = None
    hint: Hint | None = None
    passed: list[str] = Field(default_factory=list)
    iterations: int = 0
    next: list[str] = Field(default_factory=list, description="Nodes the graph runs on resume")
    checkpoints: int = 0


class Checkpoint(BaseModel):
    id: str
    created_at: datetime | None
    next: list[str]
    stage_id: str | None
    outcome: str | None


class RunHistory(BaseModel):
    status: RunStatus
    checkpoints: list[Checkpoint]


class RunInProgress(Exception):
    pass


def build_graph(
    curriculum: Curriculum,
    store: ProjectStore,
    tutor: Tutor,
    checkpointer: BaseCheckpointSaver,
    publish: Publish,
    provider: str | None = None,
):
    async def gate(state: PipelineState) -> PipelineState:
        project = await store.get(state["project_id"])
        stage = curriculum.get(state["stage_id"])
        if project is None or stage is None:
            raise ValueError(f"unknown project {state['project_id']} or stage {state['stage_id']}")
        await publish("run.node", project=project.id, stage=stage.id, payload={"node": "gate"})
        await publish("gate.started", project=project.id, stage=stage.id)

        async def on_check(check: CheckResult) -> None:
            await publish(
                "gate.check", project=project.id, stage=stage.id, payload=check.model_dump()
            )

        result = await run_gate(stage, project.root, on_check, package=project.package)
        await store.record_gate(project, result)
        await publish(
            "gate.finished",
            project=project.id,
            stage=stage.id,
            payload={"passed": result.passed, "current_stage": project.current_stage},
        )
        passed = list(state.get("passed", []))
        if result.passed:
            passed.append(stage.id)
            outcome = "complete" if curriculum.after(stage.id) is None else "running"
        else:
            outcome = "failed"
        return {
            "gate": result.model_dump(mode="json"),
            "passed": passed,
            "iterations": state.get("iterations", 0) + 1,
            "outcome": outcome,
        }

    def after_gate(state: PipelineState) -> str:
        match state["outcome"]:
            case "failed":
                return "coach"
            case "complete":
                return END
            case _:
                return "advance"

    async def coach(state: PipelineState) -> PipelineState:
        stage = curriculum.get(state["stage_id"])
        gate_result = GateResult.model_validate(state["gate"])
        failures = [(c.description, c.detail) for c in gate_result.checks if not c.passed]
        await publish(
            "run.node", project=state["project_id"], stage=stage.id, payload={"node": "coach"}
        )
        try:
            hint = await tutor.coach(stage, failures, provider)
        except (StructuredFailure, ProviderError) as e:
            # The gate result is the evidence; a missing hint must not hide it.
            logger.error("coach hint unavailable: %s", e)
            return {"hint": None}
        return {"hint": hint.model_dump()}

    async def advance(state: PipelineState) -> PipelineState:
        following = curriculum.after(state["stage_id"])
        if following is None:
            raise ValueError(f"no stage after {state['stage_id']}")
        # Everything above runs again on resume; nothing above has a side effect.
        interrupt(
            {
                "opened": following.id,
                "message": f"Stage {following.number}, {following.title}, is open. "
                "Do its tasks, then run the pipeline again to check its gate.",
            }
        )
        await publish(
            "run.node", project=state["project_id"], stage=following.id, payload={"node": "advance"}
        )
        return {"stage_id": following.id, "gate": None, "hint": None, "outcome": "running"}

    graph = StateGraph(PipelineState)
    graph.add_node("gate", gate)
    graph.add_node("coach", coach)
    graph.add_node("advance", advance)
    graph.add_edge(START, "gate")
    graph.add_conditional_edges(
        "gate", after_gate, {"coach": "coach", "advance": "advance", END: END}
    )
    graph.add_edge("coach", END)
    graph.add_edge("advance", "gate")
    return graph.compile(checkpointer=checkpointer, name="assembler-pipeline")


class PipelineRunner:
    """Starts, resumes and inspects a project's run. One run per project at a time."""

    def __init__(
        self,
        curriculum: Curriculum,
        store: ProjectStore,
        tutor: Tutor,
        checkpointer: BaseCheckpointSaver,
        publish: Publish,
        provider: str | None = None,
    ) -> None:
        self._curriculum = curriculum
        self._graph = build_graph(curriculum, store, tutor, checkpointer, publish, provider)
        self._publish = publish
        self._running: set[str] = set()
        # Two steps per stage plus the coach; anything beyond this is a bug, not progress.
        self._recursion_limit = 2 * len(curriculum.stages) + 3

    def _config(self, project_id: str) -> dict[str, Any]:
        return {
            "configurable": {"thread_id": project_id},
            "recursion_limit": self._recursion_limit,
        }

    async def run(self, project: Project) -> RunStatus:
        """Resumes a paused run, or starts a new one at the project's current stage."""
        if project.id in self._running:
            raise RunInProgress(f"project {project.id} is already running")
        config = self._config(project.id)
        snapshot = await self._graph.aget_state(config)
        resuming = bool(snapshot.next and snapshot.interrupts)
        payload: Any = (
            Command(resume=True)
            if resuming
            else PipelineState(
                project_id=project.id,
                stage_id=project.current_stage,
                gate=None,
                hint=None,
                passed=[],
                iterations=0,
                outcome="running",
            )
        )
        self._running.add(project.id)
        await self._publish(
            "run.started",
            project=project.id,
            stage=project.current_stage,
            payload={"resumed": resuming},
        )
        try:
            await self._graph.ainvoke(payload, config)
        except GraphRecursionError as e:
            logger.error("pipeline run for %s hit the iteration limit: %s", project.id, e)
        finally:
            self._running.discard(project.id)
        status = await self.status(project.id)
        await self._publish(
            "run.finished",
            project=project.id,
            stage=status.stage_id,
            payload={"outcome": status.outcome, "opened": status.opened},
        )
        return status

    async def status(self, project_id: str) -> RunStatus:
        config = self._config(project_id)
        snapshot = await self._graph.aget_state(config)
        values: dict[str, Any] = snapshot.values or {}
        if not values:
            return RunStatus(project_id=project_id, outcome="idle")
        opened = None
        if snapshot.interrupts:
            opened = (snapshot.interrupts[0].value or {}).get("opened")
            outcome = "paused"
        elif snapshot.next:
            outcome = "running"
        else:
            outcome = values.get("outcome", "running")
        count = 0
        async for _ in self._graph.aget_state_history(config):
            count += 1
        return RunStatus(
            project_id=project_id,
            outcome=outcome,
            stage_id=values.get("stage_id"),
            opened=opened,
            gate=GateResult.model_validate(values["gate"]) if values.get("gate") else None,
            hint=Hint.model_validate(values["hint"]) if values.get("hint") else None,
            passed=values.get("passed", []),
            iterations=values.get("iterations", 0),
            next=list(snapshot.next),
            checkpoints=count,
        )

    async def history(self, project_id: str, limit: int = 50) -> RunHistory:
        status = await self.status(project_id)
        checkpoints: list[Checkpoint] = []
        async for snap in self._graph.aget_state_history(self._config(project_id), limit=limit):
            values = snap.values or {}
            checkpoints.append(
                Checkpoint(
                    id=snap.config["configurable"].get("checkpoint_id", ""),
                    created_at=snap.created_at,
                    next=list(snap.next),
                    stage_id=values.get("stage_id"),
                    outcome=values.get("outcome"),
                )
            )
        return RunHistory(status=status, checkpoints=checkpoints)
