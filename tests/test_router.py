"""The router: cascade on confidence, route streams by length, survive a missing large model."""

import json

import pytest

from assembler.models.router import RouterProvider
from assembler.models.structured import structured
from assembler.safeguards import UpstreamError
from assembler.service import Assembler
from assembler.tutor.tutor import TutorDraft
from tests.fakes import FakeProvider

LOW = json.dumps({"answer": "maybe", "citations": [], "confidence": 0.2})
HIGH = json.dumps({"answer": "surely", "citations": [1], "confidence": 0.95})


class Named(FakeProvider):
    def __init__(self, name, **kw):
        super().__init__(**kw)
        self.name = name
        self.model = f"{name}-model"


class Down(Named):
    async def structured(self, prompt, schema, *, system=None, purpose=""):
        raise UpstreamError("large is unfunded")

    async def stream(self, prompt, *, system=None, purpose=""):
        raise UpstreamError("large is unfunded")
        yield ""  # pragma: no cover


async def test_confident_small_answer_is_not_escalated():
    small, large = Named("small", structured_texts=[HIGH]), Named("large", structured_texts=[LOW])
    events = []

    async def publish(type, **kw):
        events.append((type, kw["payload"]))

    router = RouterProvider(small, large, confidence=0.6, publish=publish)
    assert router.name == "auto" and router.model == "small-model -> large-model"
    result = await router.structured("q", TutorDraft)
    assert result.value.answer == "surely" and result.usage.provider == "small"
    assert large.calls == [] and events == [
        ("router.routed", {"purpose": "", "to": "small", "reason": "confident"})
    ]


async def test_low_confidence_escalates_to_large():
    small, large = Named("small", structured_texts=[LOW]), Named("large", structured_texts=[HIGH])
    router = RouterProvider(small, large, confidence=0.6)
    result = await router.structured("q", TutorDraft, purpose="tutor.ask")
    assert result.value.answer == "surely" and result.usage.provider == "large"
    assert len(small.calls) == 1 and len(large.calls) == 1


async def test_validation_failure_escalates_and_the_retry_wrapper_sees_one_attempt():
    small, large = Named("small", structured_texts=["{}"]), Named("large", structured_texts=[HIGH])
    router = RouterProvider(small, large)
    result = await structured(router, "q", TutorDraft, max_attempts=3)
    assert result.value.answer == "surely" and result.attempts == 1


async def test_unavailable_large_leaves_the_small_answer_standing():
    small, large = Named("small", structured_texts=[LOW]), Down("large")
    events = []

    async def publish(type, **kw):
        events.append(kw["payload"]["reason"])

    router = RouterProvider(small, large, publish=publish)
    result = await router.structured("q", TutorDraft)
    assert result.value.answer == "maybe" and result.usage.provider == "small"
    assert "large unavailable" in events[-1]
    # With no small answer to fall back on, the failure propagates.
    with pytest.raises(UpstreamError):
        await RouterProvider(Named("s", structured_texts=["{}"]), Down("large")).structured(
            "q", TutorDraft
        )


async def test_streams_and_completions_route_once_by_length():
    small, large = Named("small", text="short"), Named("large", text="long")
    router = RouterProvider(small, large, long_prompt_tokens=10)
    assert (await router.complete("hi")).text == "short"
    assert (await router.complete("x" * 400)).text == "long"
    parts = [p async for p in router.stream("y" * 400) if isinstance(p, str)]
    assert "".join(parts).strip() == "long"
    assert (await router.count_tokens("a b c")) == 3


def test_service_offers_auto_when_both_named_providers_exist(settings):
    settings.router_small, settings.router_large = "small", "large"
    assembler = Assembler(settings, providers={"small": Named("small"), "large": Named("large")})
    names = {m.name for m in assembler.models()}
    assert names == {"small", "large", "auto"}
    assert "auto" not in assembler.breakers  # the router has no breaker; its providers do
    alone = Assembler(settings, providers={"small": Named("small")})
    assert {m.name for m in alone.models()} == {"small"}
