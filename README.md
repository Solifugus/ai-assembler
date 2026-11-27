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
uv run assembler serve     # http://localhost:8000  (PWA, API, SSE events, tutor)
uv run pytest              # tests
uv run ruff check          # lint
```

Infrastructure for later iterations (Postgres with pgvector, Redis) is described in
`compose.yaml`:

```sh
podman compose up -d       # needs podman-compose or docker-compose as the provider
```

## Models

The tutor needs a model provider. Two are built in and selectable in the app:

- **claude**: the Claude API through the official SDK. Credentials come from
  `ANTHROPIC_API_KEY` (or an `ant auth login` profile). Default model `claude-opus-5-5`.
- **ollama**: a local model through Ollama at `localhost:11434`. Default `llama3.2:3b`;
  `ollama pull llama3.2:3b` once.

`ASSEMBLER_DEFAULT_PROVIDER=ollama` makes the local model the default. Every call's
tokens, latency and cost appear at `/api/usage` and in the app header.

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
