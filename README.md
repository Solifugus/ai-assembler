# ai-assembler

ai-assembler guides an AI-engineering project through the professional pipeline and
teaches the tools along the way. It holds **projects**, moves each through **five
stages** (foundation, model consumption, orchestration and retrieval, production
scale, operations), and for every stage offers a **lesson**, an LLM **tutor**, hands-on
**tasks**, and an automated **gate** that checks the target project before the next
stage opens.

It is built with the stack it teaches: FastAPI with server-sent events, Pydantic
structured outputs, LangGraph, MCP, Postgres with pgvector, Redis, containers,
DeepEval and Ragas evaluation gates in CI, and Langfuse/OpenTelemetry tracing.

The design document is `docs/design.md`. Read it first. `docs/new-project-guide.pdf` is
the printable walk from an empty repository to five green gates (`make guide` rebuilds it
from the curriculum).

## Run it

```sh
podman compose up -d       # Postgres (pgvector) on 5433 and Redis 8 on 6379; needs podman-compose
uv sync                    # Python 3.12 virtualenv with the base dependencies
uv run assembler stages    # list the five stages from curriculum/stages.yaml
uv run assembler serve     # http://localhost:8000  (PWA, API, SSE events, tutor, MCP)
uv run pytest              # tests (the Postgres ones skip when it is not running)
uv run ruff check          # lint
```

The service migrates the database on start (`uv run assembler migrate` does it by
hand) and ingests the corpus in the background. Without Postgres it runs on a memory
store and index and says so in `/health`.

## Pipeline runs, scaffolding and MCP

A project moves through the stages by running its pipeline: the current gate runs,
and on a pass the next stage opens and the run pauses at a checkpoint in Postgres. Do
the stage's tasks, then run it again; it resumes from the checkpoint, in this process
or a later one. On a failed gate the tutor returns a typed hint.

```sh
uv run assembler scaffold /path/to/project --stage 1-foundation --package my_app
```

writes the stage's task skeletons into the project (also a button in the app, a route
and an MCP tool): module docstrings that say what to build, signatures, and tests that
fail until the code exists. Files already there are kept. The skeletons live under
`curriculum/skeletons/<stage>/<task>/` with `<project>` standing for the package.

The same operations are MCP tools, over stdio (`assembler mcp`) and at
`http://localhost:8000/mcp` on the running service.

## Use it from Claude Code

```sh
claude mcp add assembler -- uv run --directory "$PWD" assembler mcp
```

Then ask Claude Code to list the stages, register a project, run its pipeline, ask the
tutor or search the corpus. `docs/claude-code.md` has the details, including why this
is the cheaper way to put a frontier model on the assembler: a Claude Code subscription
covers Claude Code, while the `claude` provider below bills API credits per token.

## Retrieval

The tutor grounds every answer on passages retrieved from the lessons, the design
document and your notes (`ASSEMBLER_CORPUS_DIRS=/path/to/notes`). Documents are chunked
by heading into parent sections and child paragraphs; children are matched by a lexical
pass and a vector pass fused by rank, then reranked; the model reads the parents and
cites passage numbers, which become citations with source and heading.

```sh
uv run assembler ingest                 # re-read the corpus (unchanged files skipped)
uv run assembler search "rank fusion"   # the hits with the rank each pass gave them
ollama pull nomic-embed-text            # the embedding model, once
```

The app has the same search under the tutor, and the header shows the corpus size.

## Caches and safeguards

Tutor answers and explanations are cached in Redis: exactly, by provider, model, stage
and question, and semantically, by the question's embedding in a Redis 8 vector set
above a cosine threshold. A hit is marked on the answer and counted in `/health`. Redis
down means a memory cache; `ASSEMBLER_CACHE=off` disables caching.

Every provider sits behind a timeout and a circuit breaker. A run of transport, HTTP or
timeout failures opens the breaker; calls then fail at once with 503 until a cooling
period passes and one trial call succeeds. `/health` shows each breaker's state, and
`/ready` is the readiness probe. Creating a project for a root that already has one
returns that project.

## Containers and Kubernetes

```sh
make image                              # build localhost/ai-assembler:dev with podman
podman compose --profile app up -d      # run it beside the stores on :8000
make kind-up kind-load deploy           # a kind cluster, the image loaded, deploy/k8s applied
```

The image is two stages (uv build, slim runtime), runs as a non-root user, carries the
migrations and corpus, and declares a health check. The Kubernetes manifests are plain
YAML with a kustomization: Deployment with readiness and liveness probes, Service,
ConfigMap, Secret placeholders, Postgres StatefulSet, Redis Deployment. kind and kubectl
are needed for the last line (`https://kind.sigs.k8s.io`); the manifests are validated by
the tests without them. With rootless podman, set `KIND_EXPERIMENTAL_PROVIDER=podman`.

Containers reach the host's Ollama through an alias (`host.containers.internal` under
compose, `ollama-host` in Kubernetes, which `make deploy` points at the address the kind node
resolves `host.containers.internal` to). Ollama listens only on loopback by default, so the host must run it with
`OLLAMA_HOST=0.0.0.0` (a systemd override on `ollama.service`), or the ConfigMap must
point at a remote Ollama machine instead.

## The pilot

The first project the assembler guides is `../lendcheck`: loan documents in,
compliance findings out, checked against Regulation B. `docs/pilot.md` is the walk
through the five stages in the pilot's terms, and what the assembler provided (design,
corpus, golden notices, skeletons) versus what is written by hand (every task).

## Evaluation, traces and budgets

```sh
uv run assembler evals run --provider ollama   # every golden question through the tutor, cache off, three layers
uv run assembler evals gate                    # thresholds (evals/thresholds.yaml) and regression vs evals/baseline.json
uv run assembler evals baseline                # promote the latest run to be the baseline
uv run assembler evals calibrate               # how well the judge agrees with your labels (evals/golden/labels.yaml)
```

The golden sets live in `evals/golden/`: tutor questions with reference answers, required
and forbidden phrases and the source a citation must point at, and retrieval queries with
the passage that must come back. Each answer is scored by deterministic checks, by
embedding similarity to the reference, and by an LLM judge (faithfulness and correctness,
0 to 3, with a reason). Runs are written to `evals/runs/` and are not committed; the
promoted baseline is. `.github/workflows/evals.yml` runs the model-free layers on every
push and the model layers when the repository has an `ANTHROPIC_API_KEY` secret or an
`OLLAMA_URL` variable; otherwise it says they were skipped. DeepEval's metrics run on the
same providers through an adapter (`uv sync --extra operations`).

Every request is traced with OpenTelemetry: `GET /api/traces` returns recent requests as
span trees (retrieval, rerank, cache, each model call with its tokens and cost) and the
app shows the last question's trace under the answer. `ASSEMBLER_OTLP_ENDPOINT` exports
the same spans to Jaeger (`make tracing`, UI on `localhost:16686`) or Langfuse.

`GET /api/operations` reports cost per question, latency p50/p95 per purpose and
availability against the three budgets in settings; the header shows them.
`docs/operations.md` is the runbook.

## Models

The tutor needs a model provider. Two are built in and selectable in the app, plus a
router over them:

- **claude**: the Claude API through the official SDK. Credentials come from
  `ANTHROPIC_API_KEY` (or an `ant auth login` profile). Default model `claude-opus-5-5`.
- **ollama**: a local model through Ollama at `localhost:11434`. Default `llama3.2:3b`;
  `ollama pull llama3.2:3b` once. Also the embedding provider (`nomic-embed-text`),
  since the Claude API has no embeddings endpoint.

- **auto**: a router. Structured calls go to the small model (`ASSEMBLER_ROUTER_SMALL`)
  and are escalated to the large one (`ASSEMBLER_ROUTER_LARGE`) when the draft's own
  confidence is low or validation fails; streams over a length go large directly. A
  failed escalation leaves the small answer standing.

`ASSEMBLER_DEFAULT_PROVIDER=ollama` makes the local model the default. Every call's
tokens, latency and cost appear at `/api/usage` and in the app header.

## Layout

```
docs/design.md       the design document; every iteration starts by updating it
docs/claude-code.md  driving the assembler from Claude Code over MCP
docs/lessons/        one folder per stage; the lesson is also the tutor's corpus
curriculum/          stages, tasks and gate checks as data (stages.yaml)
migrations/          numbered SQL files; applied in order on start
deploy/              kind cluster config and Kubernetes manifests (kustomize)
docs/operations.md   the runbook: budgets, what is measured where, what to do when over
src/assembler/       the service: api, pipeline, models, tutor, retrieval, cache, mcp, evals, observability
web/                 the progressive web app (no framework)
evals/               golden sets, thresholds, the committed baseline; runs/ is local
tests/               regression tests kept from every iteration
```

## License

Apache-2.0.
