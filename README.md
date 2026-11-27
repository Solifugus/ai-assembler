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

The design document is `docs/design.md`. Read it first.

## Run it

```sh
uv sync                    # Python 3.12 virtualenv with the base dependencies
uv run assembler stages    # list the five stages from curriculum/stages.yaml
uv run assembler serve     # http://localhost:8000  (PWA, API, SSE events)
uv run pytest              # tests
uv run ruff check          # lint
```

Infrastructure for later iterations (Postgres with pgvector, Redis) is described in
`compose.yaml`:

```sh
podman compose up -d       # needs podman-compose or docker-compose as the provider
```

## Layout

```
docs/design.md       the design document; every iteration starts by updating it
docs/lessons/        one folder per stage; the lesson is also the tutor's corpus
curriculum/          stages, tasks and gate checks as data (stages.yaml)
src/assembler/       the service: api, pipeline, models, tutor, retrieval, cache, mcp, evals
web/                 the progressive web app (no framework)
evals/golden/        golden datasets for the evaluation gate
tests/               regression tests kept from every iteration
```

## License

Apache-2.0.
