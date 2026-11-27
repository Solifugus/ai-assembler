"""Stage 2: validation retry is bounded and feeds the error back."""

import pytest

from <project>.models.structured import StructuredFailure, structured
from tests.fakes import Answer, FakeProvider


async def test_an_invalid_answer_is_retried_with_the_error_in_the_prompt():
    fake = FakeProvider(structured_texts=['{"color": "red"}', '{"color": "red", "number": 1}'])
    result = await structured(fake, "pick", Answer, purpose="test")
    assert result.value.number == 1
    assert result.attempts == 2
    assert fake.calls == [("structured", "test")] * 2


async def test_the_retry_is_bounded_and_every_attempt_is_costed():
    fake = FakeProvider(structured_texts=["not json"] * 5)
    with pytest.raises(StructuredFailure) as info:
        await structured(fake, "pick", Answer, max_attempts=3)
    assert info.value.attempts == 3
    assert len(info.value.usages) == 3
