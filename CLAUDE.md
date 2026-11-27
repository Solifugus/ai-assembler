# ai-assembler — working notes for agents

Read `docs/design.md` before changing anything. Every iteration begins by updating
the design document, then the code follows it. Decisions live in the design doc's
"Decisions" section; record new ones there rather than asking when a sensible default
exists.

## Conventions

- Python 3.12 via `uv`. Run everything with `uv run …`. Never `pip install`.
- Python is formatted by ruff (4-space indentation). JS, HTML and CSS use tabs.
  YAML uses 2 spaces.
- Dependencies: only the industry tools the curriculum teaches (see design §6) plus the
  standard library. The PWA has no framework and no build step.
- Each stage's dependencies are an optional group in `pyproject.toml`; install with
  `uv sync --extra <group>` only when the iteration that teaches them begins.
- Logs start with the time, then a short description, then details. Errors are
  collected and logged; they do not stop the service unless they must.
- Tests live in `tests/` and are kept for regression. Run `uv run pytest` and
  `uv run ruff check` before committing.
- Branch is `master`. Grep for secrets before every push (`make secrets`).
- Documentation explains what the system is and why, as a comparison against the
  alternatives, never as a history of how it got there.

## Model calls

Every model call goes through a `Provider` (`src/assembler/models/`). Never import the
Anthropic SDK or call Ollama outside that package. Structured output goes through
`models.structured.structured()` so validation retry and usage recording are uniform.
Tag every call with a `purpose`. Tests use `tests/fakes.py:FakeProvider`, never the
network. Load the `claude-api` skill before touching `models/claude.py`.

## Service layer, store and graph

Routes (`api/app.py`), MCP tools (`mcp/server.py`) and the CLI are thin shells over
`service.py:Assembler`; put an operation there once and call it from all three. Projects
go through the `ProjectStore` protocol (memory and Postgres); tests use the memory
store (`settings.store = "memory"`), and `tests/test_store.py` runs against a throwaway
schema when Postgres is up. Schema changes are a new numbered file in `migrations/`;
never edit an applied one. Graph nodes in `pipeline/graph.py` must be idempotent up to
their `interrupt()` call and every loop must have a bound.

## Retrieval

The corpus (lessons, `docs/design.md`, `ASSEMBLER_CORPUS_DIRS`) goes through
`retrieval/ingest.py` into a `ChunkIndex` (memory or Postgres), and every tutor call is
grounded by `retrieval/search.py:HybridRetriever` (lexical and dense fused by rank, then
a `Reranker`). The model cites passage numbers; `tutor.py` expands them. Tests use the
fake provider's hashed embeddings (64 dimensions) with `reranker="none"`; the Postgres
index test needs the throwaway schema's search_path to include `public`, where the
pgvector extension lives. Changing the embedding model is a new migration (the vector
column has a fixed dimension). `docs/claude-code.md` explains the two ways to pay for
a frontier model; keep it in step with the providers.

## Caches and safeguards

Caching is in `service.py` (`ask`, `explain`), never in the tutor or a provider; the
`Cache` protocol (`cache/`) has Redis 8 (vector sets) and memory implementations and
tests use memory (`settings.cache = "memory"`; `tests/test_cache.py` builds its own
Redis cache under a test prefix). Every provider is wrapped in
`models/resilience.py:ResilientProvider` by the service: add infrastructure error types
there, never count model behaviour as a failure. New loops get a bound in the same
commit; new creating tools must be idempotent. `deploy/k8s/` is validated by
`tests/test_safeguards.py`; keep the kustomization list complete.

## Operations

Evaluation lives in `src/assembler/evals/` and calls the model only through `Provider`
(the judge is purpose `eval.judge`); the golden sets, thresholds and the committed
baseline are under `evals/` and runs under `evals/runs/` are not committed. A new golden
item needs a reference answer and at least one deterministic check. Spans are opened by
the service, the retriever and `ResilientProvider` through `observability.Telemetry`,
never by the tutor or a raw provider; a new operation gets a root span in `service.py`.
The router (`models/router.py`) is provider `auto` and must never turn a missing large
model into an error. `/api/operations` derives budgets from the ledger and the request
log; a new kind of request records itself with `_record_request`. DeepEval is behind
`uv sync --extra operations` and its test skips without it.

## Scaffolding and the pilot

`assembler scaffold` copies `curriculum/skeletons/<stage>/<task>/` into a project with
`<project>` substituted and never overwrites; `tests/test_scaffold.py` scaffolds every
stage into a temporary project and runs ruff on it, so a skeleton must be lint-clean
and parse. A skeleton gives docstrings, signatures and failing tests, not bodies; every
task has one (the test checks). The pilot is `~/development/lendcheck` (its own git
repository on `master`); `docs/pilot.md` is the walk. Do not write the pilot's task code.

## Adding a stage, task, or gate check

Edit `curriculum/stages.yaml`. Stages are data, not code. A lesson lives at
`docs/lessons/<stage-id>/lesson.md`; a task's skeleton at
`curriculum/skeletons/<stage-id>/<task-id>/`. Gate check kinds are implemented in
`src/assembler/pipeline/gates.py`; add a new kind there and document it in the design.

## Teaching contract

The assembler scaffolds and checks. Matthew writes the key code of each task
himself. Do not complete a task on his behalf unless he asks.
