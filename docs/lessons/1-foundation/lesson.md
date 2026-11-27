# Stage 1 — Foundation

Most of an AI system is ordinary systems engineering: an API, a database, caching,
error handling, deployment. This stage makes sure that part is solid before any model
is called, because every later stage adds a non-deterministic component on top of it,
and a flaky foundation makes model problems impossible to tell apart from service
problems.

## 1. Asynchronous Python

An AI service spends most of its time waiting: on a model provider, on a database, on
an embedding call. Asynchronous code lets one process hold many of those waits at once
without threads. The rules that matter:

- `async def` functions are coroutines; they run only when awaited or scheduled.
- Never block the event loop. A synchronous HTTP call or `time.sleep` inside a
  coroutine stops every other request. Use async clients (`httpx.AsyncClient`) or run
  blocking work in a thread with `asyncio.to_thread`.
- Structure concurrency: `asyncio.TaskGroup` runs related tasks and cancels the rest
  when one fails. Prefer it to bare `create_task`, whose failures are easy to lose.
- Put a timeout on every await that leaves the process. `asyncio.timeout(seconds)` is
  the simplest form.

Compare: threads give the same concurrency with harder reasoning about shared state;
synchronous code with many worker processes is simpler but wastes memory on waits. For
I/O-bound services, async is the field's default and what the AI libraries assume.

## 2. API architecture

The API is a contract. FastAPI enforces it with Pydantic models: a request body that
does not match the schema is rejected before your code runs, and the response is
validated on the way out. Habits to keep:

- Every body is a Pydantic model. No bare dictionaries cross the boundary.
- Resources, not verbs. `GET /projects/{id}`, `POST /projects/{id}/gate`.
- Thin routes. A route validates, calls one function from the owning package, and
  returns a model. Logic in routes is logic you cannot test without HTTP.
- Errors are models too. A consistent error shape with a code the client can switch on.

The generated OpenAPI document at `/docs` is not decoration: it is how another team,
or an agent, learns your API without reading your code.

## 3. Streaming: SSE and WebSockets

Model output arrives token by token, and gates and ingestion take seconds. Users
should see progress, which means the server pushes.

**Server-sent events** are plain HTTP: a long-lived response with `text/event-stream`
content, one `data:` line per event. The browser's `EventSource` reconnects by itself
and passes the last event id. Proxies and load balancers understand it because it is
just HTTP. Use SSE for everything the server tells the client.

**WebSockets** are bidirectional. They cost a protocol upgrade, their own keepalive,
and more proxy configuration. Use them only when the client must stream too, such as
a chat where the user can interrupt the model mid-answer.

The assembler's own event stream is one SSE endpoint fed by an in-process bus. Open
`/api/events` with `curl -N` and watch it while you use the app.

## 4. Relational databases

Postgres is the one store this project needs. It holds relational state, full-text
search, and (with pgvector) embeddings, which means one system to run, back up and
explain. A separate vector database is a second system you must justify.

Habits:

- The schema lives in migrations, applied by a tool, never by hand in a console.
- Every index has a reason you can state, usually a query you measured.
- Use connection pooling; an async service opens many short connections otherwise.
- Keep `institution_id`-style tenancy columns on every row from the start if more
  than one tenant will ever share a database. Adding them later is a migration of
  every table.

## 5. Tests in CI

Tests run on every push, and a red build blocks the merge. For an AI service the
tests at this stage are ordinary: routes return the right shapes, the event bus
delivers, the schema migrates up and down. The evaluation gate for model behaviour
comes in stage 5, but it will sit in the same workflow file you write now.

## Tasks

The tasks for this stage are listed in the app and in `curriculum/stages.yaml`. You
write the code; the assembler scaffolds and checks.

## Gate

The gate passes when the project has a `pyproject.toml`, a CI workflow, and
`ruff check` and `pytest` both succeed.
