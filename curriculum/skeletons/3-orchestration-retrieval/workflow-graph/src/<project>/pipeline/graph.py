"""The workflow as a LangGraph graph: typed state, nodes per step, a checkpointer, a bound.

Stage 3, task "Express the workflow as a LangGraph graph" (lesson 3, §1 and §2). A
graph rather than a hand-rolled loop because a checkpointed graph can pause, survive a
restart and resume from where it was, and its shape can be drawn. Rules that come with
it: every loop has a hard bound (MAX_ITERATIONS as the recursion limit); the code before
an `interrupt()` runs again on resume, so it must be idempotent; the state is a
TypedDict so every node reads and writes known keys.

To write:
- `State`: the keys your pipeline carries from the first node to the last (the input
  document, what was extracted, what was retrieved, the findings, the iteration count,
  the outcome).
- One node function per step; edges between them; a conditional edge where the flow
  branches.
- `build_graph(checkpointer)` compiles the graph with the checkpointer; callers pass a
  `thread_id` in the config so a run can be resumed.
- Prove the resume: run, kill the process (or the test), run again with the same
  thread id, and check the graph continued rather than restarted.

The tests in tests/test_graph.py pass when this is done; one of them you write.
"""

from typing import Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver

MAX_ITERATIONS = 10


class State(TypedDict, total=False):
    """What flows between nodes. Fill in the keys your pipeline needs."""

    iterations: int
    outcome: Literal["running", "failed", "complete"]
    result: dict[str, Any] | None


def build_graph(checkpointer: BaseCheckpointSaver):
    """The compiled graph with its checkpointer and recursion limit."""
    raise NotImplementedError("stage 3: nodes, edges, checkpointer, bound")
