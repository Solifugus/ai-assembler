# Stage 2 — Model consumption

A model is a non-deterministic component with a price tag. This stage is about calling
it with programmatic precision: one interface for every call, typed output instead of
parsed prose, a budget for the context window, and a record of what each call cost.
Nothing here is specific to one vendor. The assembler's own provider layer
(`src/assembler/models/`) is the worked example throughout.

## 1. One provider interface

Every model call in a system goes through one protocol: `complete`, `stream`,
`structured`, `embed`, `count_tokens`. Two implementations sit behind it, the Claude
API through the official SDK and Ollama over HTTP. The tutor, the evaluations and later
the router are written against the protocol and never import a vendor SDK.

Compare the alternative, where each feature calls the SDK it was written with. A model
swap then touches every feature, cost cannot be totalled, and a test needs the network.
With a protocol, a swap is configuration, the ledger sees every call, and tests use a
fake provider that returns scripted answers in a millisecond.

Every result carries `Usage`: provider, model, tokens in and out, cache tokens,
latency, cost. A call that cannot report its usage is a call you cannot govern.

## 2. Tokens, pricing and the context window

Models read and write tokens, not characters; a token is roughly four characters of
English and fewer of code or other languages. Price is quoted per million tokens, with
input and output priced differently (output is five times input on current Claude
models) and cached input priced far below fresh input. Cost per call is therefore

    input_tokens × input_price + output_tokens × output_price (+ cache terms), ÷ 1,000,000

and the pricing table in `models/pricing.py` is what makes that visible. Keep it
current; a stale price is a silent misreport.

Count before you send. The Claude API has a `count_tokens` endpoint for exact counts
on the model you will use. Do not reach for `tiktoken` or another vendor's tokenizer:
tokenizers differ, and a wrong count is worse than no count because it looks right.
Ollama has no tokenizer endpoint, so the provider estimates and says so in its name
and docstring. Know which of your numbers are measured and which are estimates.

The context window is the budget for everything in one call: system prompt, history,
retrieved passages, the question, and the answer. Current frontier models offer a
million tokens, which removes the hard ceiling but not the cost: you pay for every
token you send. Local models are smaller, and a 3B-parameter model on a 4 GB GPU has a
few thousand tokens of comfortable room.

## 3. Lost in the middle

Models attend best to the beginning and the end of a long prompt and worst to the
middle. Put the instructions first and the question last; put the most important
grounding near either end and the least important in between. When you retrieve
passages (stage 3), rank them and place the best at the edges rather than appending in
arrival order. This is also why "stuff everything in" is a poor strategy even when it
fits: more middle means more lost.

## 4. Sampling: temperature and top-p

Generation picks each token from a probability distribution. Temperature scales that
distribution (lower is more deterministic, higher is more varied) and top-p truncates
it to the smallest set of tokens whose probabilities sum to p. For extraction,
classification and anything structured, you want determinism: temperature 0 on Ollama,
and on the Claude API the current models remove the sampling parameters entirely and
let adaptive thinking and an `effort` level govern the trade-off instead. For creative
or exploratory text, raise temperature. Never tune both temperature and top-p at once;
you will not know which did what.

## 5. Local models: Ollama, vLLM and quantization

Running a model locally teaches what the API hides. Ollama serves quantized models on
one machine over HTTP and is the right first step: pull a model, call `/api/chat`,
read `prompt_eval_count` and `eval_count` for your token counts. vLLM is the serving
engine for throughput on real GPUs, with continuous batching and paged attention; it
arrives in stage 4 when the question becomes requests per second rather than "does it
run".

Quantization stores weights in fewer bits (8, 4, sometimes fewer) so a model fits in
less memory and runs faster, at some cost in quality. A 4-bit 3B model is about 2 GB
and fits a 4 GB GPU entirely; a 4B model at 2.5 GB spills partly into system memory
and runs several times slower. Watch `ollama ps` for how much of a model is in VRAM.

Two things the assembler learned the hard way, which you will meet too:

- **Thinking models leak.** A model trained to reason before answering (qwen3, for
  example) may keep reasoning in plain text even with thinking switched off,
  producing thousands of tokens and a closing tag before the answer. For a streamed
  explanation that is unusable. Prefer a non-thinking model for plain generation, or
  handle the thinking channel explicitly.
- **Constrained decoding is not validation.** Ollama's `format` parameter and the
  Claude API's `output_format` both make the model emit JSON that matches a schema's
  shape. Neither guarantees every Pydantic constraint (a range, a pattern, a
  cross-field rule). Validate anyway.

## 6. Structured outputs

The most consequential habit in this stage: never parse model prose with regular
expressions. Declare the shape you want as a Pydantic model and make the model fill it.

- On the Claude API, `messages.parse(..., output_format=Schema)` uses constrained
  decoding and returns a validated instance on `parsed_output`.
- On Ollama, pass `format=Schema.model_json_schema()` and validate the text with
  `Schema.model_validate_json`.

Then wrap one attempt in a bounded retry (`models/structured.py`): on validation
failure, send the error text and the previous answer back and ask again, at most two
or three times, recording usage for every attempt because failed attempts cost money
too. In the assembler the tutor's answer is such a schema (`TutorAnswer`: answer,
citations, next task, confidence), which is what lets the interface render citations
as citations rather than hunting for them in prose.

Describe the fields. A `Field(description=...)` on each attribute is sent with the
schema and is the cheapest prompt engineering you will ever do.

## 7. Refusals, fallbacks and errors

A frontier model can decline a request on safety grounds. It arrives as a normal
response with a `refusal` stop reason, not an exception, so check the stop reason
before reading content. On the Claude API the provider enables server-side fallbacks,
which re-run a declined request on a fallback model in the same call; the assembler
raises `RefusedError` when the whole chain declines.

Catch specific errors in order: a rate limit (retry after the header says), a server
error (retry with backoff, which the SDK already does), a bad request (do not retry;
fix the request), a connection error. One broad `except` loses the distinction between
what to retry and what to fix.

## 8. LLMOps, in one paragraph

Everything above becomes operations once it runs daily: which model and effort each
purpose uses, what each purpose costs per call and per day, which prompts changed and
when, and whether a change made answers better or worse. The ledger (`models/ledger.py`)
is the first piece: every call tagged with a purpose, totalled by model. Stage 5 adds
the evaluations and traces that turn the ledger into governance.

## Tasks

The tasks for this stage are listed in the app and in `curriculum/stages.yaml`: the
provider interface, structured output with retry, a context budget, and a local-model
comparison. You write them in your project; the tutor explains and reviews.

## Gate

The gate passes when the project has `models/provider.py` and `models/structured.py`
and the model tests pass.
