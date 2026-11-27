# Operating the assembler: budgets, evaluation, traces, routing

The runbook for stage 5. What each number means, where it is measured, what it is
today, and what to do when it is over. The design is in `docs/design.md` §7; the lesson
is `docs/lessons/5-operations/lesson.md`.

## Budgets

Three targets, set as environment variables and measured by `GET /api/operations` over
the process's lifetime. The app header shows them, green within budget and yellow over.

| Budget | Setting | Default | Measured as |
|---|---|---|---|
| Cost per question | `ASSEMBLER_BUDGET_COST_PER_QUESTION_USD` | 0.02 | Cost of every tutor and retrieval call (purposes `tutor.*`, `retrieval.query`, `retrieval.rerank`) divided by questions asked, cached or not |
| Latency p95 | `ASSEMBLER_BUDGET_LATENCY_P95_MS` | 30000 | The 95th percentile of whole `tutor.ask` requests as the caller saw them, cache checks and reranking included |
| Availability | `ASSEMBLER_BUDGET_AVAILABILITY` | 0.99 | Questions that got an answer divided by questions asked; a 502 or 503 counts against it, a cached answer counts for it |

Per question rather than per call because a question is what the user pays for and waits
for, and one question is two to five model calls. The whole request rather than the model
call because the user waited for the cache check and the reranker too. The process
lifetime because that is what one replica can know; a fleet view belongs to the trace
collector.

**Today's values** (llama3.2:3b on the development machine's 4 GB GPU, LLM reranker on,
Postgres index, measured by the first iteration 5 evaluation run):

| Number | Value | Budget | Note |
|---|---|---|---|
| Cost per question | $0.0000 | $0.02 | Local models cost nothing per token; the budget exists for the `claude` and `auto` providers |
| Latency p95 (tutor.ask) | 15.8 s | 30 s | Mean 11.1 s; the reranker call and generation are the two large spans |
| Availability | 1.0 | 0.99 | Over the evaluation run; breakers closed throughout |

**When cost is over.** Read `/api/usage` by model: the reranker makes one call per
question and the coach one per failed gate, so the cheap fixes are `ASSEMBLER_RERANKER=none`
or a smaller reranking model (`ASSEMBLER_RERANK_PROVIDER`), then routing
(`ASSEMBLER_DEFAULT_PROVIDER=auto`) so only low-confidence drafts reach the API, then
the semantic cache threshold (a lower `ASSEMBLER_SEMANTIC_THRESHOLD` hits more and risks
wrong hits; measure it as stage 4 asks). Prompt caching on the Claude API lowers the
input price of the repeated system prompt; the ledger shows cache-read tokens.

**When latency is over.** Open the trace (`/api/traces`, or the app) and read which span
is large. On the local model the reranker is the usual answer: it reads ten passages per
question. Reduce `ASSEMBLER_RERANK_CANDIDATES`, switch to the cross-encoder
(`uv sync --extra rerank`, `ASSEMBLER_RERANKER=cross-encoder`), or move Ollama to a
machine with more VRAM so the model does not spill to CPU. Generation time scales with
`ASSEMBLER_RETRIEVAL_K` (passages the model reads) and the answer length the prompt
asks for.

**When availability is over.** `/health` shows which breaker opened and the last error.
An open `ollama` breaker is the host Ollama down or unreachable from the container (see
the host alias notes in the README); an open `claude` breaker with a 401 is unfunded or
misconfigured credentials. The service degrades deliberately: Postgres down means the
memory store, Redis down means the memory cache, a provider down means 503 on that
provider only. Switch the default provider or the router's large provider rather than
restarting.

## Evaluation

```sh
uv run assembler evals run --provider ollama   # the suite, cache off; writes evals/runs/<id>.json
uv run assembler evals gate                    # the latest run vs evals/thresholds.yaml and evals/baseline.json
uv run assembler evals baseline                # promote the latest run
uv run assembler evals calibrate               # judge vs your labels in evals/golden/labels.yaml
uv run assembler evals runs                    # the runs on disk and the current baseline
```

Metrics a run carries and what they mean:

| Metric | Meaning | Threshold |
|---|---|---|
| `deterministic.pass_rate` | Share of deterministic checks passed (required phrases, forbidden phrases, citation to the expected source, next task) | ≥ 0.6 |
| `semantic.similarity` | Mean embedding cosine between the answer and the reference | ≥ 0.6 |
| `retrieval.hit_rate`, `retrieval.mrr` | Share of retrieval items whose expected source came back in the top 6; mean reciprocal rank | ≥ 0.75 |
| `judge.faithfulness` | Mean judge score for "every claim is supported by the passages", 0 to 1 | ≥ 0.6 |
| `judge.correctness` | Mean judge score for "says what the reference says", 0 to 1 | ≥ 0.5 |
| `latency.p95_ms`, `latency.mean_ms` | Whole `ask` requests during the run | ≤ 60000 |
| `cost.per_question_usd`, `cost.judge_usd` | What the questions cost, and what judging them cost, separately | ≤ 0.05 |
| `items.answered` | Share of items that produced an answer at all | |

The gate also fails a `minimum` metric that falls more than `regression` (0.1) below the
baseline. A metric the run does not carry is **skipped**, never passed; the CI
model-free job produces exactly such runs (retrieval only).

**The first baseline** is the run recorded in `evals/baseline.json`
(`20261127T163636Z`, llama3.2:3b answering, reranking and judging):

| Metric | Value |
|---|---|
| deterministic.pass_rate | 0.22 |
| semantic.similarity | 0.68 |
| retrieval.hit_rate / mrr | 0.875 / 0.79 |
| judge.faithfulness | 0.83 |
| judge.correctness | 0.37 |
| latency.p95_ms | 15 820 |
| cost.per_question_usd | 0 |

Read plainly: the 3B tutor is faithful (it rarely says what the passages do not) and
weak (it often says too little: one-word answers to "should I", a sentence where the
reference has three points), and it almost never cites, which is why
`deterministic.pass_rate` is low. The thresholds in `evals/thresholds.yaml` are this
floor, set so that the gate detects a regression from it, and they are meant to be
raised when a larger local model (the RTX 3070 machine, `llama3.1:8b`) or the Claude API
answers. Two earlier runs the same day are the evidence behind two retriever changes:
with the Claude reranker unfunded (fusion order), retrieval hit 8 of 8; with the 3B model
reranking, it hit 7 of 8 and dropped one design-doc item to rank 5, so on this model the
LLM reranker is a cost without a gain and `ASSEMBLER_RERANKER=none` is the better
setting until a stronger model reranks; and the first run showed the tutor reading one
section three times, which is why the retriever now passes one candidate per parent.

**Judge calibration** is in `evals/calibration.md`, with the labels in
`evals/golden/labels.yaml`. Recalibrate whenever the judging model changes.

**Where the model comes from in CI.** `evals.yml` runs the model-free job on every push.
The full job needs an `ANTHROPIC_API_KEY` repository secret (the `claude` provider, billed
per token) or an `OLLAMA_URL` repository variable pointing at an Ollama the runner can
reach (a self-hosted runner beside the 3070 machine would do); without either it prints a
notice that the model layers were skipped. Do not fake a pass.

## Traces

Every operation is a trace: `tutor.ask` → `cache.exact`, `cache.semantic`,
`retrieval.search` (→ `retrieval.first_pass`, `retrieval.rerank` → `model.structured`),
`model.structured` (the answer, with `gen_ai.usage.*` tokens and `assembler.cost_usd`).
`GET /api/traces?limit=20` returns the newest as trees; the app shows the last question's
under the answer. The store holds the last `ASSEMBLER_TRACE_STORE_SIZE` (200) traces in
process.

To export: `make tracing` starts Jaeger (UI `http://localhost:16686`) and
`ASSEMBLER_OTLP_ENDPOINT=http://localhost:4318` sends every span there. For Langfuse, set
the endpoint to `https://<langfuse>/api/public/otel` and
`ASSEMBLER_OTLP_HEADERS="Authorization=Basic <base64 of public_key:secret_key>"`; the
assembler does not run Langfuse's stack, it speaks OTLP to one you run or rent. Under
compose, the `assembler` service passes `ASSEMBLER_OTLP_ENDPOINT` through from the
environment (`http://jaeger:4318` on the compose network).

## Routing

Provider `auto` cascades structured calls: `ASSEMBLER_ROUTER_SMALL` (ollama) answers; a
draft with confidence under `ASSEMBLER_ROUTER_CONFIDENCE` (0.6), or a validation failure,
goes to `ASSEMBLER_ROUTER_LARGE` (claude). Streams and completions over
`ASSEMBLER_ROUTER_LONG_PROMPT_TOKENS` (3000) go large directly. Every decision is a
`router.routed` event with its reason, and the ledger shows which model served. A failed
escalation leaves the small answer standing, so `auto` is safe to use while the API is
unfunded: it behaves as `ollama` with a logged reason on every would-be escalation.

To make it the default: `ASSEMBLER_DEFAULT_PROVIDER=auto`. To measure what it saves: run
the suite once with `--provider ollama`, once with `--provider claude` and once with
`--provider auto`, and compare `cost.per_question_usd` with `judge.correctness`.
