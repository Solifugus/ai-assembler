# The pilot: lendcheck through the five stages

How the assembler guides its first project, `~/development/lendcheck`, and what each
stage builds there. The pilot's own design is `lendcheck/docs/design.md`; this page is
the walk. The division is the one in `design.md` §4: the assembler scaffolds and
checks, the user writes the key code.

## The loop

```sh
# once: register the repository as a project (PWA form, MCP create_project, or:)
curl -s -X POST localhost:8000/api/projects -H 'content-type: application/json' \
  -d '{"name": "lendcheck", "root": "/home/solifugus/development/lendcheck", "package": "lendcheck"}'

# every stage:
uv run assembler scaffold ~/development/lendcheck --stage <stage-id> --package lendcheck
#   ... do the tasks in lendcheck until `uv run pytest -q` there is green ...
curl -s -X POST localhost:8000/api/projects/<id>/run        # the gate; pass opens the next stage
```

While the Anthropic API is unfunded, run the assembler with
`ASSEMBLER_DEFAULT_PROVIDER=ollama` (or `auto`): the coach's hint on a failed gate comes
from the default provider, and with `claude` unfunded it is logged and left empty.

Scaffolding writes each task's skeleton: a module docstring that says what to build and
which lesson section to read, the signatures, and tests that fail until the code
exists. Files already in the repository are never touched, so running it again after
starting a task changes nothing. The run pauses when a stage opens; on a failed gate
the coach returns a hint from the lesson. Ask the tutor about a stage with the pilot's
documents in the corpus (`ASSEMBLER_CORPUS_DIRS=/home/solifugus/development/lendcheck/docs`)
and its answers ground on the pilot's design as well as the lessons.

## Stage by stage, in lendcheck's terms

**1 Foundation.** The service with `/health` and the first typed resource: a
`Document` posted and read back. The event bus and `/api/events`. The first migration:
the `documents` table, with an index on `received` because the report list is ordered
by it. CI. The gate runs `ruff check` and `pytest -q` in the repository.

**2 Model consumption.** The `Provider` protocol with Claude and Ollama behind it, cost
from a price table. `structured()` with bounded retry. The first real model call: the
`Notice` extraction, one structured call filling the schema in the design's §6 with a
source span per field. `context.py` keeps the document and the passages inside the
budget with the important material at the edges. `docs/local-models.md` records the
extraction on `llama3.2:3b` and on the API, with validity rate, latency and cost. The
gate runs the model tests.

**3 Orchestration and retrieval.** The pipeline as a LangGraph graph: the six nodes of
the design's §4, typed state, a Postgres checkpointer, a bound on the requirement loop.
The MCP server with `check_document` and `search_regulation`, driven from Claude Code.
Chunking of `corpus/12-cfr-1002.md` by its headings (part, subpart, section, appendix)
into parents with paragraph-group children; the hybrid retriever over Postgres with a
labelled set in `evals/golden/retrieval.yaml` of at least eight queries, several of them
chosen to pull §1002.9 above Subpart B and the official interpretations. Recall at k
measured with and without the reranker. The gate runs the retrieval tests.

**4 Production scale.** The image, compose beside the stores, the kind manifests with
both probes. The exact cache on a document's digest and the semantic cache on the
retrieval queries, with a threshold chosen from paraphrase pairs. Timeouts and breakers
on both providers, proved by injecting failures. The gate builds the image.

**5 Operations.** The golden notices extended with every failure mode seen so far;
`evals/suite.py` running the six notices through the pipeline and scoring each finding
three ways (status and citation deterministically, evidence against the document
semantically, the model's reasons by a judge); calibration of the judge against the
user's labels; `evals.yml` with the model-free job always on; traces per document with
a span per node and per model call; the router sending extraction to the small model
and escalating low-confidence findings; `docs/operations.md` with the budgets measured.
The gate runs the suite's `--gate` and reads the committed baseline.

Then `docs/writeup.md` is filled from the ledger, the traces and the runs, and the
pilot is the portfolio piece the design's §2 describes.

## What the assembler provided, and did not

Provided: the pilot's design with the §1002.9 requirement checklist, the corpus with
the script that fetched it from the eCFR at a pinned date, six labelled synthetic
notices, the write-up outline with the method for each number, and the stage 1
skeletons. Not provided: any task's code. The first `pytest -q` in the pilot is red by
design, and the gate says so.
