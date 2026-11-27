# Stage 4 — Production scale

Stages 1 to 3 made something that works on one machine while you watch it. This stage
makes it something that runs when you are not watching: packaged so it starts the same
way everywhere, placed under an orchestrator that restarts it, fronted by caches so the
same question is not paid for twice, and defended so that a slow or dead upstream
degrades the service instead of taking it down. All of it is the assembler's own
`Containerfile`, `compose.yaml`, `deploy/`, `src/assembler/cache/` and
`src/assembler/safeguards.py`.

## 1. Containers

A container image is the answer to "it works on my machine": the interpreter, the
dependencies at their locked versions, the code and the files it reads, in one
artifact that starts the same way on a laptop, a CI runner and a cluster. The
assembler's `Containerfile` has two stages. The first uses `uv` to resolve the lock file
into a virtualenv; the second is a slim Python image that copies only that virtualenv
and the run-time files (curriculum, migrations, lessons, the design document, the web
app). Nothing from the build stage, not `uv`, not the caches, not the source tree, is in
the final image, which is why it is small and why a vulnerability scanner has less to
scan.

Three habits come with the file. **Run as a user**, not root, so a bug in the service
is not a bug with the host's privileges; the image creates one and switches to it.
**Declare a health check**, so the runtime can tell a hung process from a healthy one;
the image's calls `/health` and the orchestrator's probes do the same. **Put the data
the service needs inside it**: a fresh container of the assembler migrates its database
and ingests its corpus on start because the migrations and the documents shipped with
it. The alternative, mounting them from the host, works under compose and breaks the
first time the image runs somewhere else.

`compose.yaml` runs the stores for development and, with `--profile app`, the image
beside them, wired by service name (`postgres`, `redis`) on the compose network.
Ollama stays on the host and the container reaches it through the runtime's host alias.
Compose is the right tool for one machine; it is not an orchestrator.

## 2. Kubernetes

Kubernetes answers the questions compose does not: what restarts the process when it
dies, what stops traffic reaching an instance that is not ready, where configuration
and secrets come from, how many copies run. The assembler's manifests under
`deploy/k8s/` are deliberately plain YAML applied with kustomize, because the manifests
are the lesson. A **Deployment** declares the desired state (one replica of this image
with these probes and limits) and a controller keeps it true. A **Service** gives it a
stable name and port; on kind a NodePort maps it to `localhost:8000`. A **ConfigMap**
holds the configuration that is not secret and a **Secret** holds what is, both
injected as environment variables so the image is the same in every environment.
Postgres is a **StatefulSet** with a persistent volume because it has state; Redis is a
Deployment because a cache may be recreated.

The two probes are the point. The **readiness** probe (`/ready`) decides whether the
Service routes traffic to the pod; it fails until the service has started, so a pod
that is still migrating receives nothing. The **liveness** probe (`/health`) decides
whether the pod is restarted; it fails only when the process cannot answer at all. A
common mistake is one probe for both: a liveness probe that checks the database
restarts a healthy process every time the database blinks. Resource **requests** tell
the scheduler what the pod needs; **limits** stop it taking the node down.

kind runs a real Kubernetes inside a container, so the manifests you run on it are the
manifests a cluster would take. `make image kind-up kind-load deploy` is the whole path.
Helm would template these files; for a single-instance application it hides what this
stage is trying to show.

## 3. Redis and the exact cache

The cheapest model call is the one you do not make. An exact cache stores a response
under a key built from everything that makes two requests the same: provider, model,
stage and the normalised question. The assembler keeps those in Redis as plain keys
with a time to live, and in a memory cache when Redis is down, because a cache that
takes the service down with it has the wrong job description. Redis rather than an
in-process dictionary because the cache must outlive one process and be shared by
every replica, and Redis is the tool every team already runs for that.

The cache lives in the service layer, not in the provider. The service knows the key
(it knows the stage and the question); a provider knows only a prompt, and caching at
that level would also cache the coach's hints and the reranker's scores, whose inputs
change on every call. Where you put a cache is a statement about what "the same
request" means.

## 4. The semantic cache

Users do not repeat themselves exactly. "Why does the assembler use SSE?" and "Why
SSE for the events?" are one question, and an exact cache pays for both. A semantic
cache keys on the question's **embedding**: it stores the vector with the answer and,
for a new question, finds the nearest stored vector and accepts it when the cosine
similarity is above a threshold. The assembler already embeds the question for the
retriever's dense pass, so the semantic lookup costs nothing extra; the vector is
computed once and used twice.

Redis 8 made this native: a **vector set** (`VADD`, `VSIM`) answers "nearest to this
vector" in the same server as the keys, with no module and no second store. The
assembler keeps one vector set per scope (provider, model, stage), so a stage 1 answer
never satisfies a stage 3 question, and stores each answer under a key with a TTL. The
elements of a vector set do not expire by themselves, so a vector whose answer has
expired is removed when it is next found; that is the kind of small rule a cache
accumulates. Two things to know: `VSIM` scores run from 1 (identical) to 0, that is
(1 + cosine) / 2, so a cosine threshold is converted; and vectors are quantised to
eight bits by default, which is why an identical vector scores 0.998 rather than 1.

The threshold is the whole design. Too low and a question about timeouts is answered
with the cached answer about retries; too high and nothing ever hits. The assembler
starts at 0.95 and the stage task asks you to choose from data: a set of paraphrase
pairs that should hit and near-miss pairs that should not, and the hit and false-hit
rates at each threshold. Report the hit rate the cache achieves on real questions; a
cache nobody measured is a cache nobody can defend.

## 5. Timeouts

Every outbound call can hang: a model that is loading, a database behind a failed
network, a Redis that is swapping. A call without a timeout turns one slow dependency
into a service that stops answering, because every worker is waiting on it. The
assembler bounds every model call with one timeout (`ASSEMBLER_PROVIDER_TIMEOUT_SECONDS`),
the connection pool with another, and a gate's subprocess with a third, and it bounds a
stream **per chunk**, because a stream that produces its first token and then stalls
has failed just as surely as one that never started. Pick timeouts from measurement,
not from fear: a timeout shorter than the slow-but-normal case turns your own load into
failures.

## 6. Circuit breakers

A timeout bounds one call; it does nothing about the next hundred. When an upstream is
down, every request still waits the full timeout before failing, so the service is
slow and failing at once and the upstream is being hammered while it tries to recover.
A **circuit breaker** counts consecutive failures per upstream and, after a threshold,
**opens**: every call fails immediately, costing nothing, for a cooling period. Then it
goes **half-open** and lets one trial call through; success closes it, failure reopens
it. The assembler wraps every provider in `ResilientProvider`, which owns the timeout,
turns transport and HTTP failures into one `UpstreamError`, and drives the breaker.
`/health` shows each breaker's state, and the API answers 503 with that state while
one is open.

What counts as a failure is a decision. A refusal, an invalid structured answer, or a
model that cannot embed are the model working; counting them would open the breaker on
a hard question. Only infrastructure counts: connection errors, HTTP errors, timeouts.
Breaker state is per process here. Sharing it in Redis would let one replica warn the
others, and would make the cache a dependency of the defence against dependencies; for
one replica the trade is not worth it, and the design records that.

## 7. Iteration limits

Anything that loops in an AI system can loop forever: a graph whose edge keeps choosing
the same node, a structured retry whose model never satisfies the schema, an agent that
keeps calling the same tool. Every loop gets a hard bound and a bound that is reached is
a bug report, not progress. The assembler's are: LangGraph's `recursion_limit` on the
pipeline graph, the attempt count on `structured()`, the batch size and the document
list on ingestion, the candidate count the reranker reads. When you add a loop, write
its bound in the same commit.

## 8. Idempotency

A client that times out does not know whether its request happened, so it retries. A
tool that creates something must therefore create it once no matter how many times it
is called, or every retry leaves a duplicate. The assembler's `create_project` returns
the existing project when the root already has one; `run_pipeline` resumes rather than
restarts; `record_gate` appends a result and recomputes the stage from it; ingestion
skips unchanged documents by digest. The same rule appeared in stage 3 inside the
graph: code before an `interrupt()` runs again on resume. Idempotency is the property
that makes retries, resumes and replays safe, and MCP tools are called by agents that
retry.

## Tasks

The tasks for this stage are listed in the app and in `curriculum/stages.yaml`:
`containerize`, `kubernetes`, `caching` and `safeguards`. The last asks you to prove
the defences with failure injection: stop Ollama and watch the breaker open; cut the
network to Postgres and watch the service keep answering from memory; send the same
question twice and read the hit in `/health`.

## Gate

`Containerfile` and `compose.yaml` exist and `podman build -q -t gate-check .` succeeds.
