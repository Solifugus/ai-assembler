"""The context budget: count before sending, place the important material at the
edges, fail clearly when over.

Stage 2, task "Budget the context window" (lesson 2, §2 and §3). Models attend best to
the start and the end of a long prompt and worst to the middle ("lost in the middle"),
so the passages you most want read go first and last. A prompt over budget is an
error, not a silent truncation: a truncated prompt produces a confident answer to a
question the model did not fully see.

To write: `arrange()` takes passages in order of importance (index 0 the most
important) and returns them in placement order: the most important first, the second
most important last, the rest in between, best to worst from both ends inward. Count
the whole prompt (system, passages, question) with `count` and raise
ContextBudgetExceeded with the count and the budget when it is over.
"""

from collections.abc import Callable


class ContextBudgetExceeded(Exception):
    def __init__(self, tokens: int, budget: int) -> None:
        super().__init__(f"prompt is {tokens} tokens; the budget is {budget}")
        self.tokens = tokens
        self.budget = budget


def arrange(
    system: str,
    passages: list[str],
    question: str,
    *,
    budget_tokens: int,
    count: Callable[[str], int],
) -> list[str]:
    """Passages in placement order, or ContextBudgetExceeded."""
    raise NotImplementedError("stage 2: edges first, count everything, never truncate")
