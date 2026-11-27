"""The evaluation suite as a module, so the stage 5 gate can run it from any project root.

    uv run python -m evals.suite            # run the suite (same as `assembler evals run`)
    uv run python -m evals.suite --gate     # the gate on the latest run or the baseline

The curriculum's gate command for stage 5 is the second line; it is the same check
every project the assembler guides must provide. The implementation is
`assembler.evals`; this file only dispatches.
"""

import sys

from assembler.cli import app

if __name__ == "__main__":
    args = sys.argv[1:]
    if "--gate" in args:
        app(["evals", "gate", *[a for a in args if a != "--gate"]])
    else:
        app(["evals", "run", *args])
