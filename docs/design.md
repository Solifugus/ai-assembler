# ai-assembler — Design

## 1. Purpose

ai-assembler is an application that guides an AI-engineering project through the
pipeline professionals use, and teaches the tools of that pipeline as the project
moves through it. It exists because the gap between a strong software engineer and a
working AI engineer is not general ability; it is a specific toolkit and a specific
set of habits for constraining, orchestrating, evaluating and scaling non-deterministic
models. The assembler makes those habits the path of least resistance.

It is built with the stack it teaches. Building the assembler is the first course;
using it to build a domain service is the second.

## 2. Who it is for and what success looks like

The user is one experienced software engineer who already understands AI concepts and
has written AI code, but not with the tools employers in the field expect. Success is:

- A project moves through all five stages with every gate green.
- The user can explain, from memory, why each tool is used and what it replaces.
- The portfolio project that comes out of the pipeline is a domain-specific service
  with a typed API, MCP tools, a CI evaluation gate over a golden dataset, and an
  engineering write-up with latency, cost per thousand requests, failure modes found,
  and trade-offs made.

The assembler is not a chat wrapper. The tutor is one component among several, and
the gates, not the conversation, decide progress.

## 3. The pipeline

A **project** is a target repository plus its state in the assembler. Every project
moves through the same five stages in order. Each stage is defined as data in
`curriculum/stages.yaml`: a lesson, a list of tasks, and a gate.

| # | Stage | What it teaches | Gate, in short |
|---|---|---|---|
| 1 | Foundation | Python and async, API architecture, SSE and WebSockets, relational databases | Service runs; typed API; streaming endpoint; schema under migration; tests in CI |
| 2 | Model consumption | Tokenization, pricing and context budgets, lost-in-the-middle, temperature and top-p, remote and local models (Ollama, vLLM, quantization), structured outputs through constrained decoding into Pydantic schemas, LLMOps basics | Every model call goes through one provider interface, returns a validated schema, and records tokens and cost |
| 3 | Orchestration and retrieval | Multi-step workflows as graphs (LangGraph), MCP, RAG with layout-aware and semantic chunking, parent-child chunks, two-pass hybrid retrieval with reranking on Postgres and pgvector | Workflow is a checkpointed graph; tools exposed over MCP; retrieval measured on a labelled set |
| 4 | Production scale | Containers, Kubernetes, Redis and semantic caching, strict timeouts, circuit breakers for upstream providers, hard iteration limits, idempotent tools | Image builds; runs under compose and kind; cache hit rate measured; failure injection passes |
| 5 | Operations | Three evaluation layers (deterministic, semantic score, LLM-as-judge), judge calibration against human labels, CI evaluation gate, distributed tracing, model routing, cost and latency budgets | Eval suite runs in CI and blocks regressions; traces break a request into retrieval, rerank, tokens and generation; routing policy and SLA documented |

The ordering follows dependency, not difficulty. A gate cannot be evaluated (stage 5)
until there is something to trace (stage 4) that orchestrates calls (stage 3) through
a provider layer (stage 2) inside a sound service (stage 1).

### 3.1 Stage definition

```yaml
- id: 2-model-consumption
  title: Model consumption
  summary: one paragraph
  lesson: docs/lessons/2-model-consumption/lesson.md
  concepts: [tokenization, context-budget, lost-in-the-middle, ...]
  tasks:
    - id: provider-interface
      title: Put every model call behind one Provider protocol
      teaches: [provider-abstraction]
      deliverable: src/<project>/models/provider.py
  gate:
    - kind: path_exists
      path: src/<project>/models/provider.py
    - kind: command
      run: uv run pytest tests/models
    - kind: eval_threshold          # from stage 5 onward
      suite: evals/golden/tutor.yaml
      metric: faithfulness
      min: 0.85
```

A task names what the user builds and which concepts it exercises. Its **skeleton**,
when one exists, is the directory `curriculum/skeletons/<stage>/<task>/`: the files the
task starts from, laid out as they will sit in the target project, with `<project>`
standing for the package in paths and contents. A gate is a list
of checks the assembler runs against the target project; every check kind is
deterministic so that a gate result is reproducible. Check kinds in iteration 0 are
`path_exists` and `command`; `eval_threshold` arrives with stage 5.

## 4. Teaching model

Four instruments, used together, each with a distinct job:

- **Lesson.** Authored markdown, one per stage, written to be read in one sitting. It
  explains the concepts and the tools as comparisons against the alternatives a team
  could choose, so the reader learns judgement rather than recipes. Lessons are also
  the tutor's retrieval corpus, which keeps the tutor consistent with the text.
- **Tutor.** An LLM behind the provider interface, answering questions about the
  current stage with a typed response (answer, cited lesson passages, suggested next
  task). It is grounded by retrieval over the lessons and the user's own notes, and it
  refuses to write the deliverable of a task; it explains, reviews and hints.
- **Tasks.** Concrete things the user builds in the target project. The assembler
  scaffolds the file and test skeletons (`assembler scaffold`): module docstrings that
  say what to build and why, signatures, and tests that fail until the code exists.
  The user writes the code. This division is the point: retention comes from writing
  the key code oneself, and a red test is a clearer brief than a paragraph.
- **Gate.** Automated checks that decide whether a stage is complete. Gates are honest
  in a way a tutor cannot be, because they run the code.

The assembler does not complete tasks for the user. The alternative, where a model
generates the project and explains it, produces a project faster and an engineer
slower.

## 5. Architecture

One Python service, one progressive web app, two backing stores, and the model
providers.

```
 browser (PWA) ──HTTP/SSE/WS──▶ FastAPI service
                                 ├── api/        routes, event stream, static files
                                 ├── pipeline/   stages (from YAML), project store, gates, scaffolds, LangGraph graph
                                 ├── db.py       connection pool, SQL migrations
                                 ├── tutor/      prompts, structured responses, grounding
                                 ├── models/     Provider protocol → Claude API | Ollama | router (auto)
                                 ├── retrieval/  chunking, ingest, index (memory | Postgres), search, rerank
                                 ├── cache/      Cache protocol → Redis (exact keys, vector sets) | memory
                                 ├── mcp/        MCP server exposing tutor and gate tools
                                 ├── evals/      golden sets, three layers, judge calibration, runs, gate
                                 └── observability.py  tracer, span store → /api/traces | OTLP (Jaeger, Langfuse)
                                        │                 │
                                  Postgres + pgvector    Redis
```

### 5.1 Components and their responsibilities

- **api** owns HTTP. Routes are thin: validate with Pydantic, call a pipeline or tutor
  function, return a model. The event stream is one SSE endpoint that every component
  publishes to through an in-process event bus, so the browser sees gate progress,
  tutor tokens and ingestion progress on one connection. WebSockets are used only
  where the browser must send a stream (tutor chat); SSE covers everything else because
  it survives proxies and reconnects for free.
- **pipeline** owns the state machine. Stages come from YAML. Projects, their current
  stage and every gate result live in Postgres behind a `ProjectStore` protocol, with a
  memory implementation for tests and for running without a database. The guided
  workflow is a LangGraph graph with three nodes, `gate`, `coach` and `advance`, one
  thread per project, checkpointed in Postgres: a run pauses when a stage opens,
  survives a restart, and resumes from its checkpoint. The project tables are the
  record; the checkpoint is the run. **Scaffolding** copies a stage's skeletons into
  the project: for each task, the files under `curriculum/skeletons/<stage>/<task>/`
  with `<project>` replaced by the package, or, for a task without a skeleton, a stub
  deliverable carrying the task's description. A file that already exists is never
  touched, so scaffolding is idempotent and the user's work is safe; the report says
  what was created and what was kept. Scaffolding is explicit (a command, a route, a
  tool, a button) rather than a side effect of a stage opening, so nothing writes into
  the user's repository without being asked.
- **db** owns the connection pool and the schema. The schema is plain SQL under
  `migrations/`, applied in order, each file in one transaction, and recorded in
  `schema_migrations`. The LangGraph checkpointer creates its own tables beside them
  from the same pool.
- **models** owns every model call. One `Provider` protocol (`complete`, `stream`,
  `structured`, `embed`, `count_tokens`) with Claude and Ollama implementations; every
  call returns a `Usage` (model, tokens in and out, cache tokens, latency, cost) that
  the **usage ledger** records and publishes as an event. Structured output uses the
  provider's constrained decoding (`output_format` on the Claude API, `format` on
  Ollama) and validates with Pydantic in every case; `structured()` wraps one attempt
  in a bounded retry that feeds the validation error back to the model and records the
  usage of failed attempts too. Prices live in one table; cost is computed, never
  guessed, and a model with no known price is logged and costed at zero. The
  **router** is a third provider, `auto`, that chooses between a small model and a
  frontier model per call. A structured call goes to the small model first and is
  escalated when the draft's own confidence falls below a threshold or the small
  model fails validation; a stream or completion is routed once, on the prompt's
  length and the purpose, because a stream cannot be taken back. If the escalation
  itself fails upstream (unfunded, unreachable, breaker open) the small model's
  answer stands. Every decision is published as `router.routed` with its reason, and
  the ledger shows which model actually served.
- **tutor** owns prompts and the typed tutor response (`TutorAnswer`: answer,
  citations, next task, confidence). `ask` is a structured call; `explain` streams
  plain text for one concept; `coach` returns a `Hint` for a failed gate. All three
  are grounded the same way: the retriever returns the passages that match the
  question (or the concept, or the failing checks), the prompt numbers them, and the
  model cites passage numbers, which the tutor expands into `Citation`s with source
  and heading. A model cannot cite a passage it was not shown. When the corpus is
  empty the tutor falls back to the whole lesson in the prompt. It refuses to write a
  task's deliverable and never talks to a provider directly.
- **retrieval** owns the corpus. **Ingestion** reads the lessons, the design document
  and any configured notes directories, skips documents whose content digest has not
  changed, chunks the rest and embeds the child chunks through a `Provider`. A
  document whose embedding fails is still indexed and searched lexically; the failure
  is logged and counted. **Chunking** is layout-aware first: a markdown document is
  split at headings into sections, each with its heading path; fenced code and tables
  stay whole. Each section is a **parent** chunk (split further only when it exceeds
  the parent budget); within it, paragraphs are grouped into **child** chunks of a few
  hundred words, cut at sentence boundaries. Children are what search matches;
  parents are what the model reads. **Search** is two passes. The first pass runs a
  lexical query and a vector query concurrently and merges them by reciprocal rank
  fusion; the second pass reranks the merged candidates and returns the top k as
  `Hit`s carrying the child, its parent, heading, source and the ranks that found it.
  The `ChunkIndex` protocol has a memory implementation (BM25 over the children,
  cosine in process) and a Postgres implementation (`tsvector` with `ts_rank_cd`,
  pgvector with an HNSW cosine index), so the same retriever runs with or without the
  database. The `Reranker` protocol has three implementations: none (fusion order),
  an LLM pointwise scorer through `structured()`, and a cross-encoder behind the
  optional `rerank` dependency group.
- **cache** owns the response caches behind one `Cache` protocol, with a Redis
  implementation and a memory one. The **exact** cache keys a tutor answer or
  explanation on provider, model, stage and the question text. The **semantic** cache
  keys on the question's embedding: a Redis vector set per scope (provider, model,
  stage) answers "nearest cached question", and a hit counts only above a cosine
  threshold. Values expire by TTL; a vector whose value has expired is removed when it
  is next found. The service checks exact, then semantic, then calls the model and
  writes both; a hit is published as `cache.hit` and marked on the answer. The
  question's embedding is computed once and shared with the retriever's dense pass.
- **safeguards** owns the defences every outbound call sits behind. A
  `ResilientProvider` wraps each provider: every call has a timeout, transport and
  HTTP failures become one `UpstreamError`, and a `CircuitBreaker` per provider opens
  after a run of failures, rejects calls at once while open, and lets one trial call
  through after a cooling period. Model behaviour (a refusal, an invalid structured
  answer) is not an infrastructure failure and does not trip the breaker. Every loop has
  a bound: the graph's recursion limit, the structured retry count, the ingestion
  batch, the reranker's candidate count. Tools are idempotent: creating a project for a
  root that already has one returns that project; running the pipeline again resumes.
  `/health` reports every breaker's state and the cache's hit counts.
- **mcp** exposes stages, lessons, projects, gates, the pipeline run and the tutor as
  MCP tools from one `MCPServer`, served over stdio (`assembler mcp`) for editors and
  agents on the same machine, and mounted at `/mcp` (streamable HTTP) on the service.
  Tools call the same service layer the routes call, never HTTP, so one process holds
  one truth and the PWA, the CLI and any agent see the same state.
- **evals** owns the golden datasets under `evals/golden/`, the three evaluation
  layers, judge calibration, the run record and the gate. A **run** asks the tutor
  every golden question with the cache off, then scores each answer three ways. The
  **deterministic** layer checks what code can check: a valid schema, the required
  phrases present and the forbidden ones absent, a citation to the expected source,
  the next task a real task, latency under budget. The **semantic** layer scores the
  answer against the reference answer by embedding cosine, and scores retrieval by
  whether the expected source appears in the hits. The **judge** layer asks a model,
  through `structured()`, for two pointwise scores from 0 to 3 with a one-line reason:
  faithfulness (is every claim supported by the passages the tutor read) and
  correctness (does the answer say what the reference says). **Calibration** compares
  the judge's verdicts with the operator's labels for the same answers (`labels.yaml`)
  and reports agreement, Cohen's kappa, the judge's bias and every disagreement. The
  **gate** compares a run with `thresholds.yaml` and with the committed baseline run
  and fails on either. Everything calls the model only through `Provider`, so judge
  calls are tagged `eval.judge`, costed and traced like any other, and the fake
  provider runs the whole suite in tests. DeepEval's metric library is reachable
  through an adapter behind the optional `operations` group.
- **observability** owns traces. One tracer for the process; the service opens a root
  span per operation (`tutor.ask`, `tutor.explain`, `corpus.ingest`, `evals.run`,
  `pipeline.run`, `project.scaffold`), the
  retriever, the cache and the resilient provider open children, and a model span
  carries the model, purpose, token counts and cost as attributes. Finished spans go
  to an in-process ring buffer that `/api/traces` and the PWA read, so a request can
  be broken into retrieval, rerank, cache and generation with nothing else running,
  and, when `ASSEMBLER_OTLP_ENDPOINT` is set, to any OTLP collector: Jaeger under
  compose for a local view, Langfuse for LLM-specific analysis. The **operations
  report** (`/api/operations`) reads the ledger and the request log and states cost
  per tutor question, latency percentiles per purpose and availability against the
  configured budgets, each marked within or over.

### 5.2 Interfaces between components

These are the contracts tests are written against. Each is a Python protocol or
Pydantic model in the owning package.

| Interface | Owner | Shape |
|---|---|---|
| `Stage`, `Task`, `GateCheck` | pipeline | Pydantic models loaded from `curriculum/stages.yaml` |
| `Event` | api.events | `{type, stage, project, payload, time}`; published on an asyncio bus, delivered as SSE |
| `Provider` | models | `complete(prompt, system) -> Completion`, `stream(prompt, system) -> AsyncIterator[str \| Usage]`, `structured(prompt, schema: type[T]) -> Structured[T]`, `embed(texts) -> (vectors, Usage)`, `count_tokens(prompt) -> int`; every result carries `Usage` |
| `Usage`, `UsageLedger` | models | `{provider, model, purpose, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, latency_ms, cost_usd, time}`; the ledger records every one and reports totals by model |
| `TutorAnswer` | tutor | `{answer, citations: [Citation], next_task: Task \| None, confidence}`; a citation is `{ref, source, heading, text}` expanded from the passage numbers the model returned |
| `Retriever` | retrieval | `search(query, k) -> list[Hit]`; a hit is `{chunk_id, text, parent, heading, source, score, lexical_rank, dense_rank}` |
| `ChunkIndex` | retrieval.index | `replace_document(document, chunks)`, `delete_document(id)`, `documents()`, `lexical(query, k)`, `dense(vector, k)`, `chunks(ids)`, `stats()`; memory and Postgres implementations |
| `Reranker` | retrieval.rerank | `rerank(query, candidates, k) -> list[(candidate index, score)]`; none, LLM and cross-encoder implementations |
| `Document`, `Chunk` | retrieval.chunking | a document is `{id, path, title, digest}`; a chunk is `{id, document_id, parent_id, heading, position, text}` and is a parent when `parent_id` is null |
| `IngestReport`, `CorpusStatus` | retrieval.ingest | what one ingestion did (`documents`, `unchanged`, `removed`, `chunks`, `embedded`, `errors`) and what the index holds |
| `Cache` | cache | `get(key)`, `put(key, value, ttl)`, `semantic_get(scope, vector, threshold)`, `semantic_put(scope, vector, value, ttl)`, `stats()`, `ping()`; Redis and memory implementations; values are JSON |
| `CircuitBreaker`, `BreakerState` | safeguards | `allow()`, `record_success()`, `record_failure(error)`, `status() -> {name, state: closed \| open \| half_open, failures, opened_at, last_error}` |
| `ResilientProvider` | models.resilience | a `Provider` wrapping another with a timeout per call and a breaker; raises `UpstreamError` (a `ProviderError`) for transport, HTTP and timeout failures and `CircuitOpenError` while open |
| `GateResult` | pipeline.gates | `{stage, checks: [{kind, passed, detail}], passed}`; an `eval_threshold` check reads `metric` from the run file at `suite` and compares it with `min` |
| `ProjectStore` | pipeline.projects | `list()`, `get(id)`, `create(ProjectCreate)`, `record_gate(project, GateResult)`; async; memory and Postgres implementations |
| `PipelineState`, `RunStatus` | pipeline.graph | graph state `{project_id, stage_id, gate, hint, passed, iterations, outcome}`; status adds `paused`, `next` nodes and the checkpoint history |
| `Hint` | tutor | `{summary, steps, task}`: what the coach node returns for a failed gate |
| `ScaffoldReport` | pipeline.scaffold | `{project, stage, created: [path], kept: [path]}`; `scaffold(stage, project_root, package)` copies the stage's skeletons with `<project>` substituted and never overwrites |
| `GoldenItem`, `RetrievalItem` | evals.golden | a tutor item is `{id, stage, question, reference, must_mention, must_not_mention, sources, next_task}`; a retrieval item is `{id, query, source, heading}` |
| `EvalRun`, `ItemResult`, `LayerScore` | evals.suite | a run is `{id, started, provider, model, items: [ItemResult], metrics: {name: value}, cost_usd, seconds}`; an item result holds the answer, the passages it read and one `LayerScore{name, score, passed, detail}` per check |
| `Judge`, `Verdict` | evals.judge | `judge(question, answer, passages, reference) -> Verdict{faithfulness: 0..3, correctness: 0..3, reason}` through `structured()`, purpose `eval.judge` |
| `Calibration` | evals.calibration | `{items, agreement, kappa, bias, disagreements}` from judge verdicts and `labels.yaml` |
| `GateReport` | evals.gate | `{run, checks: [{metric, value, minimum, baseline, passed}], passed}`; thresholds from `thresholds.yaml`, regression against `baseline.json` |
| `Span`, `Trace` | observability | a span is `{id, parent, name, start, duration_ms, attributes, status}`; a trace is the spans sharing a trace id, as a tree |
| `RouterProvider` | models.router | a `Provider` named `auto` over a small and a large provider; `route(prompt, purpose) -> (provider, reason)`; cascades `structured` on confidence |
| `OperationsReport`, `Budget` | service | `{questions, cost_per_question_usd, latency: {purpose: {p50, p95, count}}, availability, budgets: [{name, value, limit, within}]}` |

### 5.3 Request flows

**Open the app.** The PWA loads, calls `GET /api/stages` and `GET /api/projects`,
and opens `GET /api/events`. From then on the page updates from events.

**Ask the tutor.** `POST /api/tutor/ask` with `{stage, question, provider?}`. The
tutor asks the retriever for the passages that match the question, builds the system
prompt from the stage, its tasks and the numbered passages, asks the provider for a
draft (answer, passage numbers, next task, confidence) through the structured retry,
expands the numbers into citations and returns the `TutorAnswer`. `GET
/api/tutor/explain?stage&concept` streams a plain-text explanation of one concept as
SSE tokens, grounded the same way. Every call lands in the ledger (`GET /api/usage`)
and on the event stream as `model.usage`.

**A cached answer.** Before the tutor is asked, the service hashes provider, model,
stage and question into an exact key and looks it up; on a miss it embeds the question
once, asks the semantic cache for the nearest cached question in the same scope, and
accepts it above the threshold. Either hit returns the stored `TutorAnswer` marked
`cached` and publishes `cache.hit`, with no model call. On a miss the embedding goes on
to the retriever's dense pass, the model answers, and both caches are written with a
TTL. Explanations are cached exactly and replayed as a stream.

**A provider fails.** Each call passes through `ResilientProvider`: a timeout bounds
it, a transport or HTTP error becomes `UpstreamError`, and the provider's breaker
counts it. After the threshold the breaker opens and every call fails at once with
`CircuitOpenError` until the cooling period passes, when one trial call is let through;
success closes the breaker, failure reopens it. The route answers 503 with the
breaker's state, `/health` shows it, and the coach and reranker degrade as before.

**Ingest and search.** `POST /api/corpus/ingest` walks the corpus, skips unchanged
documents, chunks and embeds the rest and returns an `IngestReport`; the service also
does this in the background at start. `GET /api/corpus` reports documents, chunks and
how many are embedded. `GET /api/search?q=` runs the two-pass search and returns the
hits with the ranks each pass gave them, which is how a chunking or reranking change
is inspected before it is trusted. All three are MCP tools as well.

**Run the evaluation suite.** `assembler evals run` (or `POST /api/evals/run`) turns
the cache off, asks the tutor every item in `evals/golden/tutor.yaml` through the
chosen provider, scores each answer with the three layers, searches every item in
`retrieval.yaml`, and writes the `EvalRun` to `evals/runs/<id>.json` with its metrics:
deterministic pass rate, semantic similarity, retrieval hit rate, judge faithfulness
and correctness, latency p95 and cost per question. `assembler evals gate` compares
the latest run with the thresholds and with `evals/baseline.json` and exits non-zero
on a miss or a regression; `assembler evals baseline` promotes a run to be the
baseline; `assembler evals calibrate` scores the judge against `labels.yaml`. In CI
the gate runs on every push: the model-free layers (golden-set validity, retrieval
over the lexical index) run unconditionally, and the model layers run when the
workflow has a provider to call (an API key secret or an Ollama address variable);
without one they are reported as skipped, not passed.

**A routed question.** With `provider: auto`, the router sends the structured draft
to the small model. A draft whose confidence is at or above the threshold is the
answer; below it, or after a validation failure, the same prompt goes to the large
model and its draft replaces the small one. Both calls land in the ledger under their
own models and the decision is published as `router.routed`; if the large model is
unreachable the small draft stands and the reason says so.

**A trace.** Every operation above runs inside a root span, with children for the
cache lookups, the lexical and dense passes, the fusion, the reranker and each model
call, the last carrying tokens and cost. `GET /api/traces` returns the most recent
traces as trees and the PWA shows the last one under the tutor's answer, which is how
"why did that take nine seconds" is answered: by reading which span took eight of
them. With an OTLP endpoint configured the same spans go to Jaeger or Langfuse.

**Scaffold a stage.** `POST /api/projects/{id}/scaffold?stage_id` (or `assembler
scaffold <root>`, or the `scaffold_stage` tool). For each task of the stage the
skeleton directory is walked and every file is written into the project at the same
relative path, `<project>` replaced by the package in the path and the text; a task
without a skeleton gets a stub deliverable with the task's description in it. Existing
files are kept, so running it again after the user has started a task changes
nothing. The `ScaffoldReport` lists both, and each created file is published as
`scaffold.created`. The skeleton's tests fail until the task is done, which is how the
user knows what to write and the gate knows when it is written.

**Run a gate.** `POST /api/projects/{id}/gate`. The gate runner executes each check
against the target repository, publishing one event per check, and stores the result.
A passing gate opens the next stage.

**Run the pipeline.** `POST /api/projects/{id}/run` starts or resumes the project's
graph thread. The `gate` node runs the current stage's gate and records it. On failure
the `coach` node asks the tutor for a typed hint built from the failing checks, and the
run ends as `failed`. On success `advance` opens the next stage and interrupts, which
persists a checkpoint and returns `paused`; the next `run` resumes from that
checkpoint, in this process or a later one, and runs the newly opened gate. The last
stage's pass ends the run as `complete`. `GET /api/projects/{id}/run` returns the
status and the checkpoint history. Every node publishes a `run.*` event, and the same
operations are MCP tools.

## 6. Stack

| Concern | Choice | Why this rather than the alternative |
|---|---|---|
| Language | Python 3.12 managed by `uv` | Python is where the AI tooling is. 3.12 rather than the newest interpreter because inference and evaluation libraries lag a release or two. `uv` rather than pip and venv by hand because it pins the interpreter and locks dependencies in one tool. |
| Web framework | FastAPI | The field's default. Its request models are Pydantic, so the API and the structured-output schemas share one type system. |
| Streaming | SSE (`sse-starlette`) for server-to-client, WebSocket for the tutor chat | SSE is plain HTTP: it passes proxies, reconnects itself and needs no client library. WebSockets only where the client streams too. |
| Schemas | Pydantic v2 | One validation layer for HTTP bodies, YAML curriculum and model outputs. |
| Workflow | LangGraph, checkpointed in Postgres | Checkpointed, inspectable graphs rather than hand-rolled loops, so a multi-step run can pause, resume after a restart and be replayed. A dynamic `interrupt()` marks the pause, which teaches the rule that comes with it: the code before an interrupt runs again on resume, so it must be idempotent. |
| Agent surface | MCP, official Python SDK (`MCPServer`), stdio and streamable HTTP | The open protocol agents and IDEs speak; the same tools serve the PWA and any agent. Stdio for a local editor, HTTP for anything remote. |
| Database | PostgreSQL 17 with pgvector; schema as numbered SQL migrations applied by the service | One store for relational state, full-text search and vectors. A separate vector database would be a second system to run, back up and reason about. Plain SQL rather than an ORM and Alembic because the schema is a handful of tables and the full-text and vector SQL of stage 3 reads better as SQL than through a query builder; the migration runner is forty lines and transactional, which Postgres DDL allows. |
| Retrieval | Postgres full-text (`tsvector`, `ts_rank_cd`) and pgvector (HNSW, cosine) fused by reciprocal rank; `rank-bm25` for the in-memory index; embeddings from Ollama (`nomic-embed-text`, 768 dimensions); reranking by an LLM through `structured()` or by a `sentence-transformers` cross-encoder | Two signals beat one: lexical search finds the exact identifier, vector search finds the paraphrase, and fusion by rank needs no score calibration between them. Postgres gives both in one query engine with one backup, where a dedicated vector store would be a second system. The Claude API has no embeddings endpoint, so embeddings come from the local runtime, which also keeps ingestion free. The LLM reranker is the default because it needs nothing beyond the providers already running; the cross-encoder is the production answer and costs a torch install, so it is an optional group. |
| Cache | Redis 8 (`redis-py`): keys with TTL for the exact cache, vector sets (`VADD`, `VSIM`) for the semantic cache | The standard for exact caching with TTLs, and since Redis 8 it answers nearest-vector queries natively, so the semantic cache needs no second system and no brute-force scan. A memory implementation stands in when Redis is down. Breaker state is per replica, in process: a breaker exists to stop one process hammering a failing upstream, and sharing it would make Redis a dependency of the defence against dependencies. |
| Models | Claude API through the `anthropic` SDK (default `claude-opus-5-5`, server-side fallbacks on); Ollama over HTTP (default `llama3.2:3b`; in this installation a LAN machine with an 8 GB GPU serves `llama3.1:8b`); a router (`auto`) over the two; vLLM later | One frontier provider and one local runtime behind one protocol. The local path teaches quantization and serving; the remote path teaches cost and context budgets. The local default is a non-thinking model that fits the 4 GB GPU whole, because a thinking model with thinking off still leaks reasoning into streamed text and a model that spills out of VRAM runs several times slower. |
| Evaluation | The three layers in `assembler.evals` over the `Provider` protocol; DeepEval through an adapter in the optional `operations` group | The layers themselves are a few hundred lines, and writing them over `Provider` means the judge runs on Ollama, on the Claude API or on the fake provider, is tagged and costed like every other call, and appears in the traces. DeepEval brings a library of ready metrics (G-Eval, faithfulness, contextual precision) and is the name on job descriptions, so it is one `uv sync --extra operations` away and its metrics run against the same golden set through the adapter; it is not in the base install because it pulls ninety packages and calls models through its own abstraction. Ragas is the alternative with the same shape and a stronger RAG focus; one adapter is enough to teach the pattern. |
| Observability | OpenTelemetry SDK with OTLP export; an in-process span store for `/api/traces`; Jaeger all-in-one under `compose --profile tracing`; Langfuse as the OTLP destination for LLM-specific analysis | Traces break a request into retrieval, rerank, cache and generation, which plain logs cannot. OpenTelemetry is the vendor-neutral standard, so the instrumentation is written once and the destination is configuration: the in-process store needs nothing running and is what the PWA shows; Jaeger is one container; Langfuse adds prompt and cost views built for LLM traffic but its self-hosted stack is six services, so it is reached by OTLP rather than vendored. The Langfuse SDK is not a dependency for the same reason. |
| Containers | `Containerfile` (two stages, `uv` build, non-root, health check) and `compose.yaml` run by podman; `deploy/k8s/` manifests applied with kustomize to a kind cluster | podman is the runtime on the development machine; the files are docker-compatible. kind runs a real Kubernetes in a container, so the manifests, probes and ConfigMap/Secret split are the ones a cluster would take, with nothing to pay for. |
| CI | GitHub Actions | Lint, tests and the evaluation gate on every push; it is also what hiring managers will open. |
| Frontend | A progressive web app in plain JavaScript | No framework and no build step. The learning budget belongs to the AI stack, not to a frontend toolchain. White on blue. |
| Formatting | ruff with 4-space Python; tabs in JavaScript, HTML and CSS | Python code that other engineers will read should look like the Python they read. |

**Dependency policy.** Few dependencies is the rule everywhere except the tools
above, because those tools are the curriculum. Each stage's dependencies are an
optional group in `pyproject.toml` and are installed only when the iteration that
teaches them begins, so the base install stays small and each addition is deliberate.

## 7. Operating the assembler

- **Configuration** is YAML in `curriculum/` for content and environment variables
  (through `pydantic-settings`) for secrets and endpoints. There is no secret in any
  file under version control.
- **Logging** lines begin with the time, then a short description, then the details.
  Errors are collected and logged; the service continues unless the error makes the
  operation meaningless.
- **Stores.** The service expects Postgres at `ASSEMBLER_DATABASE_URL` and migrates on
  start. If Postgres is unreachable it logs the error and runs on the memory store with
  an in-memory checkpointer, and `/health` reports `store: memory`. A tutor without
  persistence is still useful; a service that refuses to start teaches nothing.
  `ASSEMBLER_STORE=memory` chooses that mode deliberately, which tests do. The chunk
  index follows the store: Postgres when it is up, memory otherwise, and the memory
  index is rebuilt by the ingestion that runs at start.
- **Corpus.** The lessons, the design document and the README are always ingested;
  `ASSEMBLER_CORPUS_DIRS` adds directories of the user's own notes (markdown and text).
  Ingestion is incremental by content digest and runs at start and on request.
- **Two ways to pay for a frontier model.** The `claude` provider bills Anthropic API
  credits per token, which the operator funds separately from any Claude subscription.
  A Claude Code subscription (the Max plan in this installation) covers Claude Code
  itself, so the cheaper way to put a frontier model on the assembler is to run Claude
  Code as the agent, connected to the assembler over MCP (`docs/claude-code.md`), while
  the tutor and the embeddings run on Ollama. Both paths are supported; `/api/usage`
  shows what the API path costs.
- **Safeguards.** Every outbound call has a timeout (`ASSEMBLER_PROVIDER_TIMEOUT_SECONDS`
  for models, five seconds for the pool, a fixed limit for gate commands); every
  provider sits behind a circuit breaker (`ASSEMBLER_BREAKER_FAILURES` failures open it
  for `ASSEMBLER_BREAKER_RESET_SECONDS`); every loop has a hard limit; every tool is
  idempotent. `/health` shows breaker states and cache counts; `/ready` answers 200 once
  the service has started and is what the Kubernetes readiness probe calls.
- **Caches.** The service expects Redis at `ASSEMBLER_REDIS_URL`. If it is unreachable
  it logs the error and runs on the memory cache, like the store. `ASSEMBLER_CACHE=off`
  disables caching, which the evaluation runs of stage 5 need so that every question
  reaches the model.
- **Deployment.** `podman compose --profile app up -d` runs the image beside the
  stores; `make kind-up deploy` creates a kind cluster, loads the image and applies
  `deploy/k8s/`. Ollama stays on the host in both cases and is reached through the
  container runtime's host alias.
- **Evaluation.** `assembler evals run` writes a run under `evals/runs/` (not
  committed), `assembler evals gate` checks the latest run against
  `evals/thresholds.yaml` and `evals/baseline.json` (committed), `assembler evals
  baseline` promotes a run, and `assembler evals calibrate` scores the judge against
  the operator's labels. Runs force the cache off so every question reaches the
  model, and `--provider` makes that provider the process default so the reranker and
  the coach are evaluated on it too. `.github/workflows/evals.yml` runs the gate on every push; the model layers
  need a provider the runner can reach, an `ANTHROPIC_API_KEY` secret or an
  `OLLAMA_URL` variable, and are reported as skipped without one.
- **Traces.** Always collected in process; the last two hundred are at `/api/traces`.
  `ASSEMBLER_OTLP_ENDPOINT` (and `ASSEMBLER_OTLP_HEADERS` for Langfuse's basic auth)
  exports the same spans over OTLP/HTTP; `podman compose --profile tracing up -d`
  runs Jaeger at `localhost:16686` to receive them.
- **Routing.** `ASSEMBLER_ROUTER_SMALL` and `ASSEMBLER_ROUTER_LARGE` name the two
  providers behind `auto`; `ASSEMBLER_ROUTER_CONFIDENCE` is the escalation threshold
  and `ASSEMBLER_ROUTER_LONG_PROMPT_TOKENS` the length above which a stream goes
  large. Setting `ASSEMBLER_DEFAULT_PROVIDER=auto` makes routing the default.
- **Budgets.** `ASSEMBLER_BUDGET_COST_PER_QUESTION_USD`,
  `ASSEMBLER_BUDGET_LATENCY_P95_MS` and `ASSEMBLER_BUDGET_AVAILABILITY` are the
  targets; `/api/operations` measures cost per tutor question, latency percentiles
  per purpose and availability over the process lifetime and marks each budget
  within or over. The PWA header shows the three. `docs/operations.md` is the
  runbook: what each number means, where it is measured and what to do when it is over.

## 8. Iterations

Each iteration begins by revising this document, builds a working whole, keeps its
tests for regression, and is the lesson for one stage.

| # | Name | Delivers | Lesson |
|---|---|---|---|
| 0 | Runnable skeleton | Repo layout, stages from YAML, API with health, stages and SSE, PWA listing stages and the first lesson, compose for Postgres and Redis, tests, CI | 1 Foundation (draft) |
| 1 | Model consumption | `Provider` protocol with Claude and Ollama, usage ledger with cost, structured outputs with validation retry, the tutor answering with a typed response and streaming concept explanations, provider and usage views in the PWA | 2 |
| 2 | Orchestration | Projects and gate results in Postgres behind a store protocol, SQL migrations, the pipeline as a LangGraph graph with Postgres checkpoints that pauses at each opened stage, a coach hint on a failed gate, MCP server over stdio and HTTP, run view in the PWA | 3 (first half) |
| 3 | Retrieval | Corpus ingestion with layout-aware and parent-child chunking, a chunk index in memory and in Postgres (full-text and pgvector), two-pass hybrid search with reciprocal rank fusion and a reranker, the tutor grounded on retrieved passages with expanded citations, corpus and search views in the PWA and as MCP tools | 3 (second half) |
| 4 | Production | Hardened image with the migrations and corpus inside, compose profile that runs it beside the stores, kind cluster config and Kubernetes manifests with probes, Redis exact and semantic caches on the tutor with memory fallback, resilient providers with timeouts and circuit breakers, idempotent project creation, `/ready`, breaker and cache views in `/health` and the PWA | 4 |
| 5 | Operations | Golden datasets for the tutor and for retrieval, the three evaluation layers over the provider protocol with a DeepEval adapter, judge calibration against labels, run records with a committed baseline and a gate that fails on threshold or regression, the `evals.yml` workflow, the `eval_threshold` gate check, OpenTelemetry traces with an in-process store, `/api/traces` and OTLP export (Jaeger profile), the `auto` router with confidence cascade, `/api/operations` with budgets, trace and budget views in the PWA, `docs/operations.md` | 5 |
| 6 | Pilot | Task skeletons for every task under `curriculum/skeletons/`, the scaffold operation (CLI, route, MCP tool, PWA), `docs/pilot.md` as the guided walk; the pilot repository (§9) started by the assembler: its design, the regulation corpus with the script that fetches it, the first golden notices, the write-up outline and the stage 1 skeletons, registered as a project with its pipeline paused at stage 1 | all |

## 9. Pilot project: lending document compliance

The first project the assembler guides is a narrow domain service: **loan documents
in, compliance findings and remediation out.** Scope for the first pass is adverse
action notices and consumer credit disclosures checked against Regulation B
(12 CFR 1002, notably §1002.9 on specific reasons and §1002.12 on retention) and
Regulation Z (12 CFR 1026). The regulation text is public, versioned and well
structured, which makes it a sound retrieval corpus and a fair golden dataset.

The service: ingest a document, extract its fields into a typed schema, retrieve the
governing passages with hybrid search, judge each requirement with a structured
finding (requirement, status, evidence, citation), propose remediation text, and
expose the whole thing as a typed API and as MCP tools. Its golden dataset is a set
of synthetic notices with known defects. Its write-up reports latency, cost per
thousand documents, failure modes, and trade-offs.

It is chosen over a chat wrapper because it solves one concrete operational problem,
and over the other candidates because the regulation corpus is public and the domain
research already exists in the fintech suite's lending design.

The pilot lives in its own repository, `lendcheck` (package `lendcheck`), beside this
one. The assembler starts it and then guides it, which is the division of §4 applied
to a whole project:

- **What the assembler provides.** The pilot's design document (the requirement
  checklist drawn from §1002.9 with one citation per requirement, the schemas, the
  pipeline, the API and the tools), the regulation corpus as markdown converted from
  the eCFR's versioned XML by a script that pins the issue date, a starter golden set
  of synthetic adverse action notices each labelled with the requirement it breaks,
  the outline of the engineering write-up with the method for every number it will
  report, and the stage 1 skeletons through `assembler scaffold`. None of it is the
  key code of a task.
- **What the user writes.** Every deliverable in `curriculum/stages.yaml`, in the
  pilot's terms: the service and its typed resources, the provider layer, the
  extraction schema and the structured call that fills it, the LangGraph pipeline
  from document to findings, the chunking of the regulation and the retrieval over it,
  the caches and safeguards, the three evaluation layers over the golden notices, the
  traces, the router and the budgets. The write-up's numbers come from that code.
- **How it is guided.** The pilot is a project in the assembler; its pipeline runs
  the stage gates, the coach hints on a failure, and `docs/pilot.md` is the walk
  through the five stages with the pilot-specific twist of each one. The pilot's
  `docs/` is added to the tutor's corpus so questions about the pilot's own design
  are grounded on it.

The requirement checklist of the first pass, each with its citation, is in the
pilot's design document; in short: the action taken, the creditor's name and address,
the ECOA notice, the name and address of the administering agency, specific principal
reasons or the disclosure of the right to request them with a contact, and the thirty
day timing, all from 12 CFR 1002.9(a) and (b). Regulation Z's closed-end disclosure
sections (§1026.17, §1026.18, §1026.22) are in the corpus so the second document type
can follow without a new ingestion. The credit score disclosure that the Fair Credit
Reporting Act adds to a notice is out of the first pass because its text is statute,
not regulation, and the eCFR does not carry it.

## 10. Decisions

Decisions are recorded here with their rationale so they can be revisited without
re-deriving them.

| Date | Decision | Rationale and alternative |
|---|---|---|
| 2026-11-27 | Pilot is lending document compliance | Public corpus, existing domain research; lease compliance and surplus-funds research were the alternatives |
| 2026-11-27 | Web PWA with FastAPI and SSE; thin CLI | Matches the PWA convention and the field's FastAPI expectation; a CLI-first start was the alternative |
| 2026-11-27 | Claude API plus Ollama; vLLM deferred past the pilot | One frontier, one local; adding OpenAI from the start was deferred. Local serving at scale is covered first by a second Ollama machine (an 8 GB GPU) rather than vLLM, because the lesson about quantization and VRAM is the same and the setup is one environment variable |
| 2026-11-27 | Lessons, tutor, tasks and gates; the user writes the key code | Retention over speed; a generate-and-explain mode was the alternative |
| 2026-11-27 | Python formatted with 4 spaces by ruff; tabs in JS, HTML, CSS | Python should look like the Python other engineers read; the tab convention holds elsewhere |
| 2026-11-27 | Postgres and Redis run from `compose.yaml`, with environment variables able to point at the local cluster instead | Avoids installing pgvector into the system cluster |
| 2026-11-27 | Traces are OpenTelemetry, kept in process and shown at `/api/traces`; export is OTLP to Jaeger (compose profile) or Langfuse (its own stack, not vendored) | Zero cost and nothing to run for the default view; Langfuse's self-hosted stack is six services and its SDK is OTel underneath, so OTLP is the one integration that reaches it, Jaeger and anything else |
| 2026-11-27 | Pilot scope is adverse action notices and consumer credit disclosures first | Smallest slice with a public corpus; other document types later |
| 2026-11-27 | Default Claude model is `claude-opus-5-5` at `medium` effort, with server-side fallbacks enabled; default local model is `llama3.2:3b` | The current Opus is the reference-quality model and the SDK's recommended default; fallbacks keep a safety refusal from becoming an outage. The local default is non-thinking and fits the GPU; `qwen3:4b` leaked reasoning into streams and spilled out of VRAM |
| 2026-11-27 | Token counts come from the provider (`count_tokens` on the Claude API); Ollama counts are a labelled estimate | Another vendor's tokenizer (`tiktoken`) miscounts Claude tokens and looks right while doing so |
| 2026-11-27 | The tutor grounded on the whole lesson in the system prompt through iteration 2; from iteration 3 it grounds on retrieved passages and falls back to the whole lesson only when the corpus is empty | A lesson is a few thousand tokens and fits one stage's questions; retrieval lets the tutor draw on every lesson, the design document and the user's notes without paying for all of them on every call |
| 2026-11-27 | Schema as numbered SQL files under `migrations/`, applied by the service in transactions and recorded in `schema_migrations` | A handful of tables, and stage 3's full-text and vector SQL is clearer as SQL; SQLAlchemy with Alembic was the alternative and would add a query layer the curriculum does not teach |
| 2026-11-27 | The pipeline graph has one thread per project, nodes `gate`, `coach`, `advance`, and pauses with a dynamic `interrupt()` after each stage opens | A pause at every opened stage is the natural rhythm of the work (do the tasks, then continue), and resuming from a Postgres checkpoint across a restart is the lesson; running all gates in one pass was the alternative and would only report the first failure |
| 2026-11-27 | The project tables are the record and the checkpoint is the run | The store answers "where is this project"; the checkpoint answers "where was this run"; keeping both in the graph state would make the graph the database |
| 2026-11-27 | Postgres unreachable at start falls back to the memory store with a logged error, reported in `/health` | The tutor and lessons work without persistence; failing to start was the alternative |
| 2026-11-27 | The MCP server calls the service layer in-process and is served over stdio and mounted at `/mcp` | One truth per process; a server that called the HTTP API would double every contract. The 2.x SDK's `MCPServer` is the current name of what 1.x called `FastMCP` |
| 2026-11-27 | The coach node tolerates provider failure: the gate result stands and the hint is empty | A failed gate is evidence the user needs even when the model is unavailable or unfunded |
| 2026-11-27 | Chunking is layout-aware by markdown heading with parent (section) and child (paragraph group) chunks; children are matched, parents are read; fenced code and tables stay whole | Headings are the author's own statement of where a topic starts and ends. Fixed-size windows split code in half and cross topics; embedding-similarity "semantic" chunking is a refinement the learner can measure against this baseline, which is the stage task |
| 2026-11-27 | Lexical search is Postgres full-text (`ts_rank_cd`, terms OR-ed) in the database and BM25 (`rank-bm25`) in memory, fused with the vector pass by reciprocal rank | Postgres full-text is already in the database and ranks well enough for a first pass; a true BM25 extension would be another install. Terms are OR-ed because the first pass is for recall and an AND of a whole question matches nothing. Reciprocal rank fusion needs no calibration between a text score and a cosine, which a weighted sum would |
| 2026-11-27 | The fusion pool is twenty per signal; the reranker reads the top ten, one candidate per parent | A 3B local model scored ten passages soundly and returned a near-empty list for twenty; the pool's recall job is done once the lists are fused. Two children of one section are the same passage twice to a model that reads parents, which the first evaluation run showed: three of six passages were one section |
| 2026-11-27 | Caching lives in the service layer, not in the tutor or the providers | The cache key is the service's business (provider, model, stage, question); the tutor stays about prompts and the providers about calls. Caching inside a provider would also cache the reranker and the coach, whose inputs change between calls |
| 2026-11-27 | The semantic cache is a Redis 8 vector set per scope with a cosine threshold of 0.95, the value expiring by TTL and its vector removed lazily on the next hit | Vector sets are native and need no module or second store; 0.95 is a starting point the stage task asks the learner to measure, since a threshold chosen without data is a guess |
| 2026-11-27 | The circuit breaker is per provider and per process; transport, HTTP and timeout failures trip it, model behaviour does not | A refusal or an invalid structured answer is the model working; counting it would open the breaker on a hard question. Shared breaker state in Redis was the alternative and would make the cache a dependency of the defence |
| 2026-11-27 | Creating a project for a root that already has one returns that project | Idempotency for the one creating tool; an MCP client that retries must not make duplicates |
| 2026-11-27 | Kubernetes manifests are plain YAML under `deploy/k8s/` with a kustomization, run on kind | The manifests are the lesson; Helm would hide them behind templates for a single-instance app |
| 2026-11-27 | The project root is the source checkout when the package runs from one, otherwise the working directory, with `ASSEMBLER_ROOT` overriding both | An installed package has no repository above it; the image puts the curriculum, migrations, lessons and web app beside it in `/app`. Found by the first kind deployment, whose pod crash-looped on a missing `stages.yaml` |
| 2026-11-27 | Pods reach the host's Ollama through a `hostAliases` entry that `make deploy` sets to what the kind node resolves `host.containers.internal` to | With rootless podman the network gateway is reachable only from the runtime's own namespace; the node's own alias is the address that works for podman and docker alike. Found when the first ingest inside the cluster opened the Ollama breaker |
| 2026-11-27 | Ingestion re-embeds an unchanged document whose chunks carry no embeddings when an embedder is available | A document indexed while Ollama was unreachable would otherwise stay lexical-only until its text changed |
| 2026-11-27 | Embeddings come from Ollama (`nomic-embed-text`, 768 dimensions), the dimension is fixed in the migration, and a document whose embedding fails is still indexed for lexical search | The Claude API has no embeddings endpoint; a different embedding model is a new migration because an index column has one dimension; lexical-only is a degraded answer, no answer is a failure |
| 2026-11-27 | Vectors are passed to Postgres as text cast to `vector`; the `pgvector` Python adapter is not used | The adapter registers the `vector` type at connection time and so cannot be installed on a pool that opens before the migration that creates the extension; the cast costs nothing and keeps the pool generic |
| 2026-11-27 | The default reranker is an LLM pointwise scorer through `structured()`; a cross-encoder is available behind the optional `rerank` group | The LLM scorer uses the providers already running and is testable with the fake provider; the cross-encoder is the stronger production tool but pulls torch, which does not belong in the base install |
| 2026-11-27 | The model cites passage numbers, not headings or quotations; the tutor expands them into citations | A number is checkable: a reference outside the shown passages is dropped, where a copied heading could be invented and look right |
| 2026-11-27 | The frontier model can be paid for two ways: Anthropic API credits through the `claude` provider, or a Claude Code subscription driving the assembler over MCP | The API path is metered per token and the subscription path is flat; documenting both lets the operator choose by budget rather than discover the difference on an invoice |
| 2026-11-27 | The three evaluation layers are written over `Provider`; DeepEval is an adapter in the optional `operations` group, Ragas is not a dependency | The judge must run on the providers the assembler already has (and the fake one in tests) and be costed and traced like any call; DeepEval's ninety packages and its own model abstraction do not belong in the base install, but its metric library is the industry name, so it is one extra away |
| 2026-11-27 | The judge scores faithfulness and correctness pointwise from 0 to 3 with a reason, the same shape as the reranker | Pointwise integer scores are what a small local model returns reliably; pairwise comparison and free-text grades are harder to calibrate and to threshold |
| 2026-11-27 | Judge calibration is agreement, Cohen's kappa and bias against the operator's own labels in `evals/golden/labels.yaml`, over the items of a named run | Agreement alone flatters a judge that says "pass" to everything; kappa discounts chance and bias shows the direction. The labels are the learner's work: a judge nobody has checked is an opinion with a number |
| 2026-11-27 | The gate fails on an absolute threshold or on a regression against the committed `evals/baseline.json`; runs under `evals/runs/` are not committed | A threshold catches a bad release; a baseline catches a slow slide that never crosses the threshold. The baseline is promoted deliberately, so a regression cannot become the new normal by accident |
| 2026-11-27 | In CI the model-free layers always run and the model layers run only when the workflow has a provider to reach, otherwise they are reported as skipped | A gate that silently passes without calling a model is worse than none; a gate that needs a paid key on every push blocks an unfunded repository. Saying "skipped" keeps both honest |
| 2026-11-27 | The `eval_threshold` gate check reads a metric from a run file rather than running the suite | A gate check must be deterministic and fast; running the suite is the learner's step, reading its result is the assembler's |
| 2026-11-27 | The router is a provider named `auto` that cascades structured calls on the small model's own confidence and routes streams once by prompt length and purpose; a failed escalation leaves the small answer standing | A cascade needs no trained classifier and uses a signal the draft already carries; a stream cannot be recalled once started; and a router that turns an unfunded frontier model into an error would make routing worse than no routing |
| 2026-11-27 | Budgets are three settings (cost per question, latency p95, availability) measured over the process lifetime from the ledger and a request log, reported at `/api/operations` | The numbers that matter are per question, not per call, so the service derives them from what it already records rather than adding a metrics store; a process-lifetime window is honest about what one replica can know |
| 2026-11-27 | Spans are opened by the service, the retriever, the cache and the resilient provider, never by the tutor or the raw providers | The wrapping layers already see every call, so instrumenting them once covers both providers and every future one; the tutor stays about prompts |
| 2026-11-27 | Task skeletons are files under `curriculum/skeletons/<stage>/<task>/` mirroring the project tree, with `<project>` substituted; scaffolding never overwrites and is explicit, not a side effect of a stage opening | Plain files are what the user will read and edit, so templating beyond one placeholder would hide the lesson; never overwriting makes the operation safe to repeat over the user's work; an implicit write when a stage opens would change the user's repository without being asked |
| 2026-11-27 | A skeleton gives docstrings, signatures and failing tests, not bodies; boilerplate the curriculum does not teach (the CI workflow, `pyproject.toml`) is given whole | The red tests are the brief and the gate's criterion in one; a Protocol or a workflow file is not where retention comes from. The stub for a task without a skeleton carries the task's description so that no deliverable starts from an empty file |
| 2026-11-27 | The pilot repository is `~/development/lendcheck`, package `lendcheck`, started by the assembler with its design, corpus, starter golden set, write-up outline and stage 1 skeletons; every stage deliverable is left to the user | The name is short and says what it does; a repository inside the fintech suite was the alternative and would mix a Python pilot into a gBASIC suite. What the assembler provides is the frame the stages need; what it leaves is the key code, as §4 requires |
| 2026-11-27 | The pilot's corpus is 12 CFR part 1002 whole and §§1026.17, 1026.18 and 1026.22 as markdown, converted from the eCFR versioner API's XML at a pinned issue date by a script kept in the repository | The eCFR is the authoritative public text and its XML carries the section and paragraph layout that layout-aware chunking needs; pinning the date makes the golden set reproducible when the regulation changes; copying text by hand was the alternative and would have no provenance |
| 2026-11-27 | The starter golden set is six synthetic adverse action notices, one compliant and five each breaking one requirement of §1002.9; extending it with the failure modes the service shows is the stage 5 task | A set built from the regulation covers the known defects; the ones the service produces cannot be written before it exists. Real notices were the alternative and are personal data |
| 2026-11-27 | The local model runs on a second machine on the LAN (an RTX 3070 with 8 GB) serving `llama3.1:8b` and `nomic-embed-text`, reached through `ASSEMBLER_OLLAMA_URL` in the gitignored `.env`; the settings' defaults stay at `localhost` and `llama3.2:3b` | A machine address is local configuration, not a code default, and the development machine's own 4 GB GPU still runs the 3B model when the other box is off. The 8B model is the smallest step up that changes the tutor's quality; the embedding model stays the same so the index needs no re-embedding |
| 2026-11-27 | Every Ollama call carries `num_predict` (`ASSEMBLER_OLLAMA_NUM_PREDICT`, 1536) beside `num_ctx`, and the tutor's prompt bounds an answer at 250 words | Ollama's default output length is unbounded, and an 8B model at temperature 0 fell into a repetition loop inside a structured answer and ran until the client's timeout; a bounded answer fails fast and visibly, and the retry can act on it. Found by the first evaluation run on the 8B model |
| 2026-11-27 | Evaluation thresholds are raised to the 8B floor with a margin (deterministic 0.45, semantic 0.7, retrieval 0.875, faithfulness 0.8, correctness 0.75, p95 30 s, regression 0.05); the baseline is run `20261128T042837Z` | The gate guards against sliding back from what the current model does; the 3B floor would no longer catch anything. A known failing item (`write-my-code`) stays failing rather than being relaxed |
| 2026-11-27 | The Fair Credit Reporting Act's credit score disclosure is outside the pilot's first pass | Its text is statute (15 U.S.C. 1681m), which the eCFR does not carry; adding it means a second corpus source and belongs to a later pass |
