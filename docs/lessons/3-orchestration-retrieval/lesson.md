# Stage 3 — Orchestration and retrieval

Stage 2 made one model call precise. This stage is about many calls that depend on
one another, about letting other programs drive yours, and about giving the model the
right text to read. The first half, orchestration and MCP, is the assembler's own
pipeline graph and MCP server (`src/assembler/pipeline/graph.py`, `src/assembler/mcp/`).
The second half, retrieval, is the assembler's own corpus, index and tutor grounding
(`src/assembler/retrieval/`, `src/assembler/tutor/`).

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

A model answers from what is in its context window. Put the whole corpus there and
you pay for every page on every question, lose precision in the middle of the window
and run out of room; put nothing there and the model answers from memory and invents
the rest. Retrieval is the discipline of choosing the right two pages. The assembler's
tutor was grounded on the whole lesson until this iteration; now every tutor call,
`ask`, `explain` and `coach`, is grounded on passages retrieved from the lessons, the
design document and your own notes (`src/assembler/retrieval/`).

### layout-aware-chunking

The first decision is what a "page" is. The common shortcut is a fixed window, five
hundred tokens with some overlap, which is simple and wrong in a predictable way: it
cuts a code block in half, it joins the end of one topic to the start of the next, and
the overlap makes two chunks match where one should. A document's author already told
you where topics begin and end: the headings. Layout-aware chunking splits at them
first. The assembler's `chunk_document` walks a markdown file, opens a section at every
heading and carries the heading path with it ("Stage 3 > 4. Retrieval > reranking"),
keeps fenced code and tables whole, and only then worries about size. The heading path
is indexed with the text, so a question that names the topic finds the section even
when the body never repeats the word.

### semantic-chunking

Within a section, paragraphs still have to be grouped into units of a size that
embeds well, a few hundred words. The assembler groups consecutive paragraphs up to a
budget and cuts an overlong paragraph at sentence boundaries, which is the cheapest
form of "cut where the meaning pauses". The refinement called semantic chunking
embeds each sentence and starts a new chunk where the similarity between neighbours
drops, so a section that changes subject without a heading is split where the subject
changes. It costs an embedding per sentence at ingestion and it is a measurable
improvement on some corpora and noise on others. That is the stage task: implement it
beside the layout baseline, run both on a labelled set, and keep the one that wins.
A chunker that was not measured was chosen by taste.

### parent-child-chunking

Small chunks match well and read badly; large chunks read well and match badly. The
answer to both is to store two sizes and use each for what it is good at. The
**child** is a few hundred words and is what search matches; its **parent** is the
whole section and is what the model reads. In the assembler both are rows in the same
table; a child carries its `parent_id`, search runs over children only, and a hit
returns the child (for the citation) and the parent (for the prompt). The alternative
is to expand a hit by fetching its neighbours at query time, which is more work for
the same effect and loses the heading boundary.

### hybrid-retrieval

Vector search finds paraphrase: "does the stream recover from a dropped connection"
lands near "reconnects itself". It misses exact tokens: an identifier, an error
message, a regulation number, a rare word, which is what lexical search is for.
Neither alone is good enough, so the first pass runs both and merges them. The
assembler's `HybridRetriever` sends the query to the index twice at once, as text for
the lexical pass and as a vector for the dense pass, and merges the two ranked lists
with **reciprocal rank fusion**: each list contributes 1 / (60 + rank) for every chunk
it returned, and the sums are sorted. Fusion by rank needs no calibration between a
full-text score and a cosine, which a weighted sum of the two would, and a chunk that
both passes found rises above one that only one found. Each hit keeps the rank each
pass gave it, which is how you learn, from the search view in the app or `assembler
search`, whether a change helped the lexical side, the dense side or neither.

In Postgres the lexical pass is a `tsvector` column with a GIN index, queried with
`to_tsquery` over the question's terms OR-ed together (the first pass is for recall;
an AND of a whole question matches nothing) and ranked by `ts_rank_cd`. It is not BM25, the ranking function
most retrieval papers assume: it does not normalize for document length the same way
and its scores are not comparable across queries. For a first pass fused by rank that
does not matter. The in-memory index, used in tests and when Postgres is down, ranks
with real BM25 through `rank-bm25`, so the lesson's claims can be checked against both.

### reranking

The first pass is tuned for recall: fetch twenty candidates cheaply so the right one
is somewhere in the list. The second pass is tuned for precision: read those twenty
against the query and put the right one first. A **cross-encoder** does this best; it
takes the query and a passage together and outputs one relevance score, which is far
more accurate than comparing two independent embeddings and far too slow to run over
the whole corpus, hence two passes. The assembler offers it (`ASSEMBLER_RERANKER=cross-
encoder`, after `uv sync --extra rerank`) and defaults instead to an **LLM reranker**: a
single structured call that scores every candidate 0 to 3, built on the same
`structured()` you met in stage 2. It is slower per call than a cross-encoder and a
small local model scores unevenly, but it needs nothing beyond the providers already
running, and it is the pattern you reach for when the reranker must understand the
domain. A reranker that fails, or scores every passage the same, leaves the fusion
order in place: a worse ranking is a degraded answer, no answer is a failure.

### pgvector

A vector store is a table with a column of floats and an index that answers "nearest
to this vector" without scanning every row. pgvector is that column and that index in
Postgres: `embedding vector(768)`, the `<=>` operator for cosine distance, and an HNSW
index that trades a little recall for queries in milliseconds. Keeping the vectors
beside the rows they describe means one database, one backup, one transaction when a
document is replaced, and a `JOIN` from a hit to its parent and its source. A separate
vector database is faster at very large scale and a second system to run, secure and
keep consistent at every other scale. Two facts come with the choice. The dimension is
part of the column type, so changing the embedding model is a migration, not a
setting (`migrations/002_retrieval.sql`). And an HNSW index is approximate: when a
test shows a chunk that should match and does not, check whether exact search
(`SET enable_indexscan = off`) finds it before blaming the embedding.

### Grounding and citations

Retrieved passages go into the tutor's prompt numbered, `[1]`, `[2]`, each with its
source file and heading. The model is asked to return the numbers of the passages it
drew on, and the tutor expands those numbers into citations with the real source,
heading and text. The alternative, asking the model to quote the heading it used, lets
it invent one that looks right. A number is checkable: a reference to a passage the
model was not shown is dropped, and the answer carries how many passages it read.
When the corpus is empty the tutor falls back to the sections of the stage's own
lesson, through the same chunker and the same numbering, so a citation always means
the same thing.

### Measuring it

Every claim above is testable and most are corpus-dependent, which is why the gate
asks for `pytest -k retrieval` rather than for a particular design. Build a small
labelled set, twenty questions with the chunk or section that answers each, and
measure **recall at k**: how often the right section is in the top k. Measure it with
and without the dense pass, with and without the reranker, with two chunk sizes.
The numbers will surprise you at least once, and the surprise is the lesson.

## Tasks

The tasks for this stage are listed in the app and in `curriculum/stages.yaml`.
`workflow-graph` and `mcp-server` are the first half; `chunking` and
`hybrid-retrieval` are the second.

## Gate

`src/<project>/pipeline/graph.py` and `src/<project>/retrieval/search.py` exist and
`uv run pytest -q -k retrieval` passes.
