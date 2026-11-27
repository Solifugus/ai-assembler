# Using the assembler from Claude Code

The assembler's operations are MCP tools, so Claude Code can drive it: list the
stages, read a lesson, register a project, run a gate or the pipeline, ask the tutor,
search the corpus. This is also the cheapest way to put a frontier model on the
assembler, for the reason in the last section.

## Connect

From the repository root, once:

```sh
claude mcp add assembler -- uv run --directory "$PWD" assembler mcp
```

That registers a stdio server named `assembler` for the current project directory.
Claude Code starts it on demand; it starts the service layer in-process, connects to
Postgres (or falls back to the memory store with a logged error on stderr), and speaks
MCP on stdout. Check it with:

```sh
claude mcp list          # the assembler server and its status
claude mcp get assembler # the exact command registered
```

To make it available in every project rather than this one, add `--scope user`. To
remove it, `claude mcp remove assembler`.

If the web service is already running (`uv run assembler serve`), the same tools are
served over HTTP, and that form shares the running process with the browser:

```sh
claude mcp add --transport http assembler http://127.0.0.1:8000/mcp
```

Use one form or the other, not both under the same name.

## Use

Inside Claude Code, the tools appear as `mcp__assembler__<tool>`. Ask in plain words
and it will pick them:

- "List the assembler stages and read the lesson for stage 3."
- "Register this repository with the assembler as project X and run its pipeline."
- "Why did the stage 3 gate fail? Ask the assembler's tutor."
- "Search the assembler corpus for reciprocal rank fusion."

The tools:

| Tool | What it does |
|---|---|
| `list_stages`, `get_stage`, `read_lesson` | The curriculum and the teaching text |
| `list_projects`, `create_project` | Projects the assembler guides |
| `scaffold_stage` | A stage's task skeletons written into the project; existing files kept |
| `run_gate` | One stage's gate against a project |
| `run_pipeline`, `pipeline_status` | Start or continue the checkpointed run; where it stands |
| `ask_tutor` | A typed, cited answer about a stage |
| `search_corpus`, `ingest_corpus`, `corpus_status` | The retrieval corpus: lessons, design document, notes |
| `usage` | Model calls, tokens and cost so far |
| `run_evals`, `eval_gate` | The golden set through the tutor and the three layers; the gate on a run |
| `operations`, `traces` | Cost per question, latency and availability against the budgets; recent traces span by span |

The teaching contract holds here as it does everywhere: the tutor explains and hints,
and the learner writes the task's code. Claude Code itself is not bound by that
contract, so if you want to keep the learning, ask it to review and explain rather than
to do the tasks.

## Two ways to pay for a frontier model

The assembler's `claude` provider calls the Anthropic API and is billed per token
against API credits, which are funded separately from any Claude subscription. A Claude
Code subscription (the Max plan here) covers Claude Code's own model use at a flat
rate and does not fund API credits.

So there are two ways to have a frontier model work on the assembler:

- **API credits**, through the `claude` provider: the tutor, the coach and the LLM
  reranker run on Claude. Metered; `/api/usage` and the app header show the cost.
- **Claude Code over MCP**, as above: Claude Code is the frontier agent and the
  assembler's own calls run on Ollama (`ASSEMBLER_DEFAULT_PROVIDER=ollama`). Flat rate,
  already paid for.

Both work at once. Embeddings always come from Ollama, because the Claude API has no
embeddings endpoint.
