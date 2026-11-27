import json

import pytest

from assembler.models.ledger import UsageLedger
from assembler.models.pricing import cost_usd, price_for
from assembler.models.structured import StructuredFailure, structured
from tests.fakes import FakeProvider, Pick


def test_pricing_known_and_unknown_models():
    price = price_for("claude-opus-5-5")
    assert price is not None
    assert cost_usd(price, input_tokens=1_000_000, output_tokens=0) == pytest.approx(4.0)
    assert cost_usd(price, input_tokens=0, output_tokens=1000) == pytest.approx(0.02)
    assert price_for("not-a-model") is None


async def test_structured_retries_with_validation_feedback():
    fake = FakeProvider(
        structured_texts=['{"color": "blue"}', json.dumps({"color": "blue", "number": 7})]
    )
    result = await structured(fake, "pick", Pick, max_attempts=3)
    assert result.value == Pick(color="blue", number=7)
    assert result.attempts == 2
    assert "did not satisfy the required schema" in fake.calls[1][1]
    assert "number" in fake.calls[1][1]  # the validation error names the missing field


async def test_structured_gives_up_after_max_attempts():
    fake = FakeProvider(structured_texts=["{}", "{}"])
    with pytest.raises(StructuredFailure) as e:
        await structured(fake, "pick", Pick, max_attempts=2)
    assert e.value.attempts == 2
    assert len(e.value.usages) == 2  # failed attempts still cost tokens and are recorded


async def test_structured_records_usage_for_every_attempt():
    seen = []

    async def on_usage(u):
        seen.append(u)

    fake = FakeProvider(structured_texts=["{}", json.dumps({"color": "red", "number": 1})])
    await structured(fake, "pick", Pick, on_usage=on_usage)
    assert len(seen) == 2


async def test_ledger_totals_and_by_model():
    ledger = UsageLedger()
    fake = FakeProvider()
    await ledger.record((await fake.complete("a")).usage)
    await ledger.record((await fake.complete("b")).usage)
    report = ledger.report()
    assert report.totals.calls == 2
    assert report.totals.input_tokens == 20
    assert report.totals.cost_usd == pytest.approx(0.0002)
    assert report.by_model["fake/fake-1"].calls == 2
    assert len(report.recent) == 2
