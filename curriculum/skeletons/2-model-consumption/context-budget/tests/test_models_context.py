"""Stage 2: the most important passages sit at the edges, and over budget is an error."""

import pytest

from <project>.models.context import ContextBudgetExceeded, arrange

words = lambda text: len(text.split())  # noqa: E731 — a one-line token counter for the test


def test_most_important_first_and_second_last():
    passages = ["first most", "second most", "third", "fourth"]
    ordered = arrange("system", passages, "question?", budget_tokens=1000, count=words)
    assert ordered[0] == "first most"
    assert ordered[-1] == "second most"
    assert sorted(ordered) == sorted(passages)


def test_over_budget_raises_instead_of_truncating():
    with pytest.raises(ContextBudgetExceeded) as info:
        arrange("system", ["a " * 50], "question?", budget_tokens=20, count=words)
    assert info.value.budget == 20
    assert info.value.tokens > 20
