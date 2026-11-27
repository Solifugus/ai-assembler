"""The evaluation suite: three layers over the golden set, a run record, and the gate.

Stage 5, task "Three evaluation layers" (lesson 5, §3 and §5). For every golden item,
run the task and score the output three ways: **deterministic** (what code can check:
schema valid, required phrases present, forbidden ones absent, the expected citation),
**semantic** (embedding cosine between the output and the reference), and a **judge**
(a model, through your structured() call, scoring faithfulness and correctness 0 to 3
with a one-line reason, under a rubric that names what each score means). Write the
run to evals/runs/<id>.json with its metrics; `--gate` compares the latest run with
evals/thresholds.yaml and the committed evals/baseline.json and exits non-zero on a
threshold miss or a regression. DeepEval or Ragas may provide the judge metrics through
an adapter; the deterministic layer is always yours.

To write: `run()`, `gate()`, and the command line below. The stage gate runs
`uv run python -m evals.suite --gate`.
"""

import argparse
import sys
from pathlib import Path

RUNS = Path(__file__).resolve().parent / "runs"
THRESHOLDS = Path(__file__).resolve().parent / "thresholds.yaml"
BASELINE = Path(__file__).resolve().parent / "baseline.json"


def run(provider: str | None = None) -> dict:
    """Every golden item through the task and the three layers; the run record, saved."""
    raise NotImplementedError("stage 5")


def gate(run_file: Path | None = None) -> bool:
    """True when the run meets every threshold and regresses on none against the baseline."""
    raise NotImplementedError("stage 5")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the evaluation suite or gate the latest run.")
    parser.add_argument("--gate", action="store_true", help="check the latest run, do not run")
    parser.add_argument("--provider", default=None)
    args = parser.parse_args(argv)
    if args.gate:
        return 0 if gate() else 1
    run(args.provider)
    return 0


if __name__ == "__main__":
    sys.exit(main())
