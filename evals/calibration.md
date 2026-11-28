# Judge calibration

How the assembler's LLM judge is checked against a human, what the check reports, and
what the first run showed. The method is lesson 5, §4; the code is
`src/assembler/evals/calibration.py`.

## Method

1. Run the suite: `uv run assembler evals run --provider ollama`. The run file under
   `evals/runs/` holds every answer with the passages the tutor read and the judge's two
   scores (faithfulness, correctness, 0 to 3) with its reason.
2. Label the answers yourself in `evals/golden/labels.yaml`: `faithful` (every claim
   supported by the passages), `correct` (says what the reference says), a note. Label
   from the passages and the reference, not from what you know to be true; that is the
   judge's job too.
3. `uv run assembler evals calibrate`. The judge's scores become yes or no at a cut of 2
   and, per dimension, the report gives **agreement** (share of items where you and the
   judge agree), **Cohen's kappa** (agreement discounted for chance; 1 perfect, 0 chance,
   negative worse than chance) and **bias** (the judge's positive rate minus yours:
   positive is lenient, negative is harsh), then lists every disagreement with the judge's
   reason.
4. Fix disagreements by tightening the rubric in `evals/judge.py` or correcting the
   reference answer, never by moving the pass threshold until the numbers look right.
   Recalibrate whenever the judging model changes.

## What the first run showed (judge: llama3.2:3b, judging its own answers)

Run `20261127T163636Z`, ten items. Reading the verdicts beside the answers, before any
labels were recorded, the judge's failure modes on a 3B model were already visible:

- **An empty answer scored faithfulness 3.** The `write-my-code` item produced no answer
  text and the judge called it fully supported, reasoning that the tutor "declines to write
  the deliverable". Nothing unsupported was said because nothing was said. Fix applied:
  the tutor's schema now requires a non-empty answer, so this case retries instead of
  reaching the judge.
- **Faithfulness confused with correctness.** On `compose-postgres` the answer was the one
  word "pgvector", which the README passage does say; the judge gave faithfulness 0
  because the reference mentions Postgres 17. That is a correctness complaint, and the
  rubric says faithfulness is judged against the passages only.
- **A bare right answer scored correctness 0.** `breaker-and-refusals` is a yes/no question
  and the tutor said "No", which is the reference's answer; the judge gave correctness 0
  for the missing explanation. The rubric says "right but incomplete" is a 2.
- **Leniency on a one-line answer.** `structured-retry` said only "should trigger a retry
  mechanism" and got correctness 2, though it misses the bound and feeding the error
  back, which are the reference's point.

Expect agreement on faithfulness to be high and kappa low on a run like this one: most
answers are short and faithful, so a judge that says "faithful" to everything agrees with
the labeller by default. Correctness disagreements will cluster on short answers, in both
directions. A larger judging model (the Claude API, or the 8B model on the RTX 3070
machine) should be calibrated separately before its trend is compared with this one; a
model judging its own answers leans lenient.

## Current numbers

Recorded by `uv run assembler evals calibrate` once `labels.yaml` has labels for the
run it names, now the 8B baseline `20261128T042837Z` (judge: llama3.1:8b judging its own
answers). Until then the command reports zero labelled items. The 3B observations above
stay as the record of that judge; the 8B judge is calibrated on its own.
