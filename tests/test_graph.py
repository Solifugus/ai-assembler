"""The pipeline graph: pause on advance, resume from the checkpoint, coach on failure."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from assembler.models.ledger import UsageLedger
from assembler.pipeline.graph import PipelineRunner, RunInProgress
from assembler.pipeline.projects import MemoryProjectStore, ProjectCreate
from assembler.tutor import Tutor
from tests.conftest import GOOD_HINT
from tests.fakes import FakeProvider


async def noop(*_args, **_kwargs) -> None:
    pass


class Harness:
    def __init__(self, curriculum, root, fake: FakeProvider, events: list | None = None):
        self.curriculum = curriculum
        self.store = MemoryProjectStore(curriculum)
        self.saver = InMemorySaver()
        self.fake = fake
        self.events = events if events is not None else []
        self.root = root
        ledger = UsageLedger(noop)
        self.tutor = Tutor({"fake": fake}, "fake", curriculum, root, ledger)
        self.runner = self.new_runner()

    def new_runner(self) -> PipelineRunner:
        """A fresh runner on the same checkpointer: what a process restart looks like."""

        async def publish(type, **kw):
            self.events.append((type, kw.get("payload", {})))

        return PipelineRunner(self.curriculum, self.store, self.tutor, self.saver, publish)


@pytest.fixture
def harness(mini_curriculum, project_dir):
    return Harness(mini_curriculum, project_dir, FakeProvider(structured_texts=[GOOD_HINT]))


async def test_run_pauses_when_a_stage_opens_and_resumes_from_the_checkpoint(harness):
    project = await harness.store.create(ProjectCreate(name="p", root=harness.root))
    (harness.root / "stage1.ok").write_text("")

    status = await harness.runner.run(project)
    assert status.outcome == "paused"
    assert status.opened == "2-second"
    assert status.passed == ["1-first"]
    assert status.gate is not None and status.gate.passed
    assert status.next == ["advance"]
    assert (await harness.store.get(project.id)).current_stage == "2-second"

    # Resume in a new runner over the same checkpointer; the open gate fails and the
    # coach hint arrives from the (fake) tutor.
    (harness.root / "stage2.ok").unlink(missing_ok=True)
    runner2 = harness.new_runner()
    status = await runner2.run(await harness.store.get(project.id))
    assert status.outcome == "failed"
    assert status.stage_id == "2-second"
    assert status.hint is not None
    assert status.hint.task == "second-task"
    assert len(status.hint.steps) == 2
    assert harness.fake.calls[0][0] == "structured"
    assert status.checkpoints > 2

    # Do the task, run again: a fresh run from the project's current stage completes.
    (harness.root / "stage2.ok").write_text("")
    status = await runner2.run(await harness.store.get(project.id))
    assert status.outcome == "complete"
    assert status.passed == ["2-second"]

    types = [t for t, _ in harness.events]
    assert types[0] == "run.started"
    assert "gate.check" in types and "run.finished" in types
    assert ("run.node", {"node": "coach"}) in harness.events


async def test_history_lists_checkpoints_and_idle_status(harness):
    project = await harness.store.create(ProjectCreate(name="p", root=harness.root))
    assert (await harness.runner.status(project.id)).outcome == "idle"
    (harness.root / "stage1.ok").write_text("")
    await harness.runner.run(project)
    history = await harness.runner.history(project.id)
    assert history.status.outcome == "paused"
    assert len(history.checkpoints) == history.status.checkpoints
    assert history.checkpoints[0].next == ["advance"]


async def test_coach_failure_leaves_the_gate_result_standing(mini_curriculum, project_dir):
    h = Harness(mini_curriculum, project_dir, FakeProvider(structured_texts=[]))  # never valid
    project = await h.store.create(ProjectCreate(name="p", root=h.root))
    status = await h.runner.run(project)  # stage1.ok is absent
    assert status.outcome == "failed"
    assert status.gate is not None and not status.gate.passed
    assert status.hint is None


async def test_concurrent_run_is_refused(harness):
    project = await harness.store.create(ProjectCreate(name="p", root=harness.root))
    harness.runner._running.add(project.id)
    with pytest.raises(RunInProgress):
        await harness.runner.run(project)
