import pytest
from fastapi.testclient import TestClient

from assembler.api.app import create_app
from assembler.pipeline.stages import load_curriculum
from assembler.settings import Settings, get_settings


@pytest.fixture
def settings() -> Settings:
    return get_settings()


@pytest.fixture
def curriculum(settings):
    return load_curriculum(settings.curriculum)


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c
