# Local models: the same task on Ollama and on the frontier model

Stage 2, task "Serve a quantized model locally and compare" (lesson 2, §4 and §5). Run
one structured task of this project on a quantized local model and on the frontier
model, record what you measured, and say what you would use for what. Fill the tables
from measurements, not impressions.

## The task measured

Which structured call, which schema, which inputs (how many), and how quality was
scored (which deterministic checks; see stage 5 for the rest).

## Models

| Provider | Model | Quantization | VRAM used | Fits the GPU whole? |
|---|---|---|---|---|
| ollama | | | | |
| claude | | n/a | n/a | n/a |

## Quality, latency and cost

| Model | Valid on first attempt | Correct | p50 latency | p95 latency | Cost per 1000 |
|---|---|---|---|---|---|
| | | | | | |

## Temperature and top-p

Same prompt, three settings each; what changed in the output and in the validity rate.

| Setting | Valid | Correct | Notes |
|---|---|---|---|
| | | | |

## What to use for what

One paragraph: which calls can go local, which must not, and why, in the numbers above.
