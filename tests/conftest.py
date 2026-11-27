import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from assembler.api.app import create_app
from assembler.pipeline.stages import load_curriculum
from assembler.settings import Settings, get_settings
from tests.fakes import FakeProvider

GOOD_ANSWER = json.dumps(
    {
        "answer": "Use SSE for server-to-client streaming.",
        "citations": [1, 99],  # 99 is not a shown passage and must be dropped
        "next_task": "streaming-endpoint",
        "confidence": 0.9,
    }
)

GOOD_HINT = json.dumps(
    {
        "summary": "The second stage's marker file is missing.",
        "steps": ["Create stage2.ok in the project root.", "Run the pipeline again."],
        "task": "second-task",
    }
)

# A two-stage curriculum whose gates are marker files, so pipeline tests are fast and
# need neither uv nor a real project.
MINI_CURRICULUM = """
stages:
  - id: 1-first
    title: First
    summary: The first stage.
    lesson: docs/lessons/missing.md
    concepts: [a]
    tasks:
      - id: first-task
        title: Make stage1.ok
        deliverable: stage1.ok
    gate:
      - kind: path_exists
        path: stage1.ok
  - id: 2-second
    title: Second
    summary: The second stage.
    lesson: docs/lessons/missing.md
    concepts: [b]
    tasks:
      - id: second-task
        title: Make stage2.ok
        deliverable: stage2.ok
    gate:
      - kind: path_exists
        path: stage2.ok
"""


@pytest.fixture
def settings(tmp_path) -> Settings:
    s = get_settings()
    s.store = "memory"
    s.evals_dir = tmp_path / "evals"  # never the repository's runs and baseline
    s.ingest_on_start = False  # tests ingest explicitly; see test_retrieval.py
    s.embed_provider = "fake"
    s.embedding_dimensions = 64
    s.reranker = "none"
    s.cache = "memory"  # never the shared Redis; tests that want Redis build their own cache
    return s


@pytest.fixture
def mini_settings(settings, tmp_path) -> Settings:
    path = tmp_path / "stages.yaml"
    path.write_text(MINI_CURRICULUM)
    settings.curriculum = path
    settings.lessons_root = tmp_path
    return settings


@pytest.fixture
def curriculum(settings):
    return load_curriculum(settings.curriculum)


@pytest.fixture
def mini_curriculum(mini_settings):
    return load_curriculum(mini_settings.curriculum)


@pytest.fixture
def project_dir(tmp_path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    return root


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider(
        structured_texts=[GOOD_ANSWER], text="SSE is plain HTTP and reconnects itself."
    )


@pytest.fixture
def client(settings, fake):
    settings.default_provider = "fake"
    # localhost base URL: the MCP mount checks the Host header against localhost patterns.
    app = create_app(settings, providers={"fake": fake})
    with TestClient(app, base_url="http://localhost:8000") as c:
        yield c
