# Stage 3 — Orchestration and retrieval

Stage 2 made one model call precise. This stage is about many calls that depend on
one another, about letting other programs drive yours, and about giving the model the
right text to read. The first half, orchestration and MCP, is the assembler's own
pipeline graph and MCP server (`src/assembler/pipeline/graph.py`, `src/assembler/mcp/`).
The second half, retrieval, arrives with the next iteration and is marked below.

## 1. Workflows as graphs

A multi-step AI workflow is a state machine: steps that read and write a shared state,
edges that decide what runs next, and loops that must end. Writing that as a
hand-rolled `while` loop with `if` branches works until the second person reads it,
the first step needs to be retried, or a run has to survive a restart. LangGraph
writes it as a graph: typed state, nodes that return updates to that state,
conditional edges, and a checkpointer that persists the state after every step.

The assembler's pipeline is three nodes. `gate` runs the current stage's gate and
records the result; a conditional edge sends a failure to `coach`, which asks the tutor
for a typed hint, and a pass to `advance`, which opens the next stage and pauses. The
state is a `TypedDict` with the project, the stage, the last gate result, the hint, the
stages passed, an iteration count and an outcome. Nothing in a node knows about HTTP
or the browser; the graph publishes events and the API delivers them.

Compare the alternatives. A plain function with a loop is shorter, but it has no
checkpoint and no inspection: when it fails at step four you learn what it printed.
A general agent loop ("call the model, let it pick a tool, repeat") is flexible, but
it makes the model decide the control flow, which is the thing you least want to be
non-deterministic. A graph puts the control flow in code where it is tested, and lets
the model do the one thing only it can do, inside a node.

Two rules come with every graph. **Bound every loop**: the assembler sets LangGraph's
`recursion_limit` to two steps per stage plus the coach, and a run that exceeds it is
a bug, not progress. **Make nodes idempotent**: a node may run twice, after a crash or
after an interrupt, so it must do nothing before its side effect that it cannot do
again.

## 2. Checkpoints, interrupts and resuming

A checkpointer saves the state after every node, keyed by a thread id. The assembler
uses one thread per project, so the project's id is the handle for its run. Two
checkpointers exist: `InMemorySaver` for tests, and `AsyncPostgresSaver`, which stores
checkpoints in Postgres through the same connection pool the project store uses.

Checkpoints give you three things a loop cannot. **Pause and resume.** The `advance`
node calls `interrupt()` with a message. LangGraph persists a checkpoint and returns;
the run is paused. The next call to run the pipeline sends `Command(resume=True)` and
the graph continues from the checkpoint, running the newly opened gate. **Survive a
restart.** Because the checkpoint is in Postgres, resuming works from a new process,
which is what `tests/test_store.py` proves by starting the service twice. **History.**
`get_state_history` lists every checkpoint with the nodes that were about to run, so
"where was this run, and when" is a query rather than a log search.

The one rule of `interrupt()` deserves its own sentence: when the graph resumes, the
interrupted node runs again from its first line, and `interrupt()` returns the resume
value instead of pausing. So everything above the `interrupt()` call must be pure. The
assembler's `advance` computes the next stage, pauses, and only then writes the
update. If it had recorded the gate before pausing, resuming would record it twice.

Why pause after every stage rather than run every gate in one pass? Because the work
between gates is the learner's, and a run that reports five failures tells you less
than one that stops at the first open stage and says "do its tasks, then continue".
The project tables are the record of where a project is; the checkpoint is the record
of where a run is. Keeping both in the graph state would make the graph the database.

## 3. MCP: tools for any agent

The Model Context Protocol is the open protocol that editors, agents and chat clients
use to call tools, read resources and fetch prompts from a server. A server declares
tools with typed input and output schemas; a client lists them and calls them by name
with JSON arguments. Claude Code, Claude Desktop and most agent frameworks speak it,
so one MCP server makes your service usable from all of them without a line of
client-specific code.

The assembler's server (`assembler mcp`) exposes the same operations the PWA uses:
list and read stages and lessons, create a project, run a gate, run the pipeline,
inspect a run, ask the tutor, read the usage ledger. Each tool is a Python function
with annotated parameters and a Pydantic return type; the SDK derives the input schema
from the signature and the output schema from the return type, so the contract is the
code. Tools call the service layer in-process, the same functions the HTTP routes
call, which is why one process has one truth.

Two transports. **Stdio**: the client launches the server as a child process and
speaks JSON-RPC over its stdin and stdout; right for an editor or an agent on the same
machine. The server must therefore never print to stdout, so the assembler logs to
stderr. **Streamable HTTP**: the server is mounted at `/mcp` on the web service for
anything remote. Both serve the same `MCPServer` object.

Compare: a REST API with an OpenAPI document also describes typed operations, and
agents can be made to call it, but every client then needs an adapter, and tool
descriptions written for people are not the descriptions a model reads well. MCP's
tool description is written for the model, and the SDK's client in the tests
(`tests/test_mcp.py`) is a client that is not your UI, which is the task's demand.

Tool design rules: a tool is idempotent or safe to repeat (`run_pipeline` resumes
rather than restarts), its description says what it does and when to use it, its
errors are returned as results rather than crashes, and it never does more than its
name says.

To use the assembler from Claude Code:

    claude mcp add assembler -- uv run --directory /path/to/ai-assembler assembler mcp

## 4. Retrieval

*Written with the next iteration.* The second half of this stage covers: why
retrieval exists (the model should read the right two pages, not the book); chunking
by layout first (headings, lists, tables) and by meaning within a section; parent and
child chunks (small for matching, parent for context); hybrid retrieval that merges
lexical (BM25 or Postgres full-text) and vector (pgvector) candidates, then reranks
them in a second pass; and measuring recall at k on a labelled set before and after
each change, because retrieval that is not measured is retrieval that is assumed.

### layout-aware-chunking
### semantic-chunking
### parent-child-chunking
### hybrid-retrieval
### reranking
### pgvector

## Tasks

The tasks for this stage are listed in the app and in `curriculum/stages.yaml`.
`workflow-graph` and `mcp-server` are the first half; `chunking` and
`hybrid-retrieval` are the second.

## Gate

`src/<project>/pipeline/graph.py` and `src/<project>/retrieval/search.py` exist and
`uv run pytest -q -k retrieval` passes.
