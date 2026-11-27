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

A task names what the user builds and which concepts it exercises. A gate is a list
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
  scaffolds the file and test skeletons; the user writes the code. This division is
  the point: retention comes from writing the key code oneself.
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
                                 ├── pipeline/   stages (from YAML), project store, gates, LangGraph graph
                                 ├── db.py       connection pool, SQL migrations
                                 ├── tutor/      prompts, structured responses, grounding
                                 ├── models/     Provider protocol → Claude API | Ollama | vLLM
                                 ├── retrieval/  chunking, ingest, index (memory | Postgres), search, rerank
                                 ├── cache/      Cache protocol → Redis (exact keys, vector sets) | memory
                                 ├── mcp/        MCP server exposing tutor and gate tools
                                 └── evals/      judges, metrics, gate runner, CI entry point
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
  record; the checkpoint is the run.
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
  guessed, and a model with no known price is logged and costed at zero.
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
- **evals** owns the golden datasets, the three evaluation layers, judge calibration,
  and the CI entry point that fails the build when a metric drops.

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
| `GateResult` | pipeline.gates | `{stage, checks: [{kind, passed, detail}], passed}` |
| `ProjectStore` | pipeline.projects | `list()`, `get(id)`, `create(ProjectCreate)`, `record_gate(project, GateResult)`; async; memory and Postgres implementations |
| `PipelineState`, `RunStatus` | pipeline.graph | graph state `{project_id, stage_id, gate, hint, passed, iterations, outcome}`; status adds `paused`, `next` nodes and the checkpoint history |
| `Hint` | tutor | `{summary, steps, task}`: what the coach node returns for a failed gate |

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
| Models | Claude API through the `anthropic` SDK (default `claude-opus-5-5`, server-side fallbacks on); Ollama over HTTP (default `llama3.2:3b`); vLLM later | One frontier provider and one local runtime behind one protocol. The local path teaches quantization and serving; the remote path teaches cost and context budgets. The local default is a non-thinking model that fits the 4 GB GPU whole, because a thinking model with thinking off still leaks reasoning into streamed text and a model that spills out of VRAM runs several times slower. |
| Evaluation | DeepEval and Ragas | Established frameworks with the three layers built in; a hand-written judge would reinvent their metrics without their calibration tooling. |
| Observability | Langfuse (self-hosted) with OpenTelemetry | Traces that break a request into retrieval, rerank, tokens and generation, which plain logs cannot. |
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
- **Corpus.** The lessons and the design document are always ingested;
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
- **Targets** (from iteration 5): cost per transaction, a latency budget per
  endpoint, and availability, each measured and shown in the PWA.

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
| 5 | Operations | Golden dataset, three evaluation layers, judge calibration, CI gate, traces, model router, cost and latency view | 5 |
| 6 | Pilot | The assembler guides the lending document compliance service (§9) through all five stages; engineering write-up | all |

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

## 10. Decisions

Decisions are recorded here with their rationale so they can be revisited without
re-deriving them.

| Date | Decision | Rationale and alternative |
|---|---|---|
| 2026-11-27 | Pilot is lending document compliance | Public corpus, existing domain research; lease compliance and surplus-funds research were the alternatives |
| 2026-11-27 | Web PWA with FastAPI and SSE; thin CLI | Matches the PWA convention and the field's FastAPI expectation; a CLI-first start was the alternative |
| 2026-11-27 | Claude API plus Ollama in early iterations; vLLM in iteration 4 | One frontier, one local; adding OpenAI from the start was deferred |
| 2026-11-27 | Lessons, tutor, tasks and gates; the user writes the key code | Retention over speed; a generate-and-explain mode was the alternative |
| 2026-11-27 | Python formatted with 4 spaces by ruff; tabs in JS, HTML, CSS | Python should look like the Python other engineers read; the tab convention holds elsewhere |
| 2026-11-27 | Postgres and Redis run from `compose.yaml`, with environment variables able to point at the local cluster instead | Avoids installing pgvector into the system cluster |
| 2026-11-27 | Langfuse self-hosted through compose | Zero cost; the cloud service is a configuration change |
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
| 2026-11-27 | The fusion pool is twenty per signal; the reranker reads the top ten | A 3B local model scored ten passages soundly and returned a near-empty list for twenty; the pool's recall job is done once the lists are fused |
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
