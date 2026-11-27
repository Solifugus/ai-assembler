"""Stage 3: the workflow is a checkpointed graph with a bound."""

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph.state import CompiledStateGraph

from <project>.pipeline.graph import MAX_ITERATIONS, build_graph


def test_the_graph_compiles_with_more_than_one_node():
    graph = build_graph(MemorySaver())
    assert isinstance(graph, CompiledStateGraph)
    nodes = [n for n in graph.get_graph().nodes if n not in ("__start__", "__end__")]
    assert len(nodes) >= 2


def test_every_loop_has_a_bound():
    assert MAX_ITERATIONS > 0


async def test_a_run_resumes_from_its_checkpoint():
    """Write this one: invoke the graph with a thread id up to an interrupt (or a node
    that stops), then invoke again with the same thread id and assert the graph
    continued from the checkpoint rather than starting over. Replace the fail() below."""
    pytest.fail("write the resume test for your graph (see the docstring)")
