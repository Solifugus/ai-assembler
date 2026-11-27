import json

import pytest
from fastapi.testclient import TestClient

from assembler.api.app import create_app
from assembler.pipeline.stages import load_curriculum
from assembler.settings import Settings, get_settings
from tests.fakes import FakeProvider

GOOD_ANSWER = json.dumps(
    {
        "answer": "Use SSE for server-to-client streaming.",
        "citations": [
            {
                "stage": "1-foundation",
                "heading": "3. Streaming: SSE and WebSockets",
                "text": "SSE is plain HTTP.",
            }
        ],
        "next_task": "streaming-endpoint",
        "confidence": 0.9,
    }
)


@pytest.fixture
def settings() -> Settings:
    return get_settings()


@pytest.fixture
def curriculum(settings):
    return load_curriculum(settings.curriculum)


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider(
        structured_texts=[GOOD_ANSWER], text="SSE is plain HTTP and reconnects itself."
    )


@pytest.fixture
def client(settings, fake):
    settings.default_provider = "fake"
    with TestClient(create_app(settings, providers={"fake": fake})) as c:
        yield c
