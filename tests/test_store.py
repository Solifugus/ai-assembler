"""The Postgres store and the Postgres checkpointer, against a throwaway schema.

Skipped when Postgres is unreachable (`podman compose up -d` provides it locally; CI
runs a pgvector service). ASSEMBLER_TEST_DATABASE_URL overrides the connection.
"""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from assembler.api.app import create_app
from assembler.db import Database
from assembler.pipeline.gates import CheckResult, GateResult
from assembler.pipeline.projects import PostgresProjectStore, ProjectCreate
from tests.conftest import GOOD_HINT
from tests.fakes import FakeProvider


@pytest.fixture
async def database(settings):
    url = os.environ.get("ASSEMBLER_TEST_DATABASE_URL", settings.database_url)
    schema = f"test_{uuid4().hex[:8]}"
    db = Database(url, settings.migrations_dir, schema=schema)
    try:
        await db.open()
    except (PoolTimeout, OSError) as e:
        pytest.skip(f"postgres unavailable: {e}")
    try:
        yield db
    finally:
        async with db.connection() as conn:
            await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await db.close()


async def test_migrations_apply_once(database):
    applied = await database.migrate()
    assert applied == ["001_projects.sql"]
    assert await database.migrate() == []


async def test_postgres_store_round_trip(database, curriculum, project_dir):
    await database.migrate()
    store = PostgresProjectStore(database, curriculum)
    assert await store.list() == []

    project = await store.create(ProjectCreate(name="Lending Compliance", root=project_dir))
    assert project.package == "lending_compliance"
    loaded = await store.get(project.id)
    assert loaded is not None and loaded.current_stage == "1-foundation"
    assert loaded.gates == {}

    failed = GateResult(
        stage="1-foundation",
        checks=[CheckResult(kind="path_exists", description="x exists", passed=False)],
    )
    await store.record_gate(loaded, failed)
    passed = GateResult(
        stage="1-foundation",
        checks=[CheckResult(kind="path_exists", description="x exists", passed=True)],
    )
    await store.record_gate(loaded, passed)

    again = await store.get(project.id)
    assert again.current_stage == "2-model-consumption"
    assert again.gates["1-foundation"].passed is True  # the latest result wins
    assert [p.id for p in await store.list()] == [project.id]
    assert await store.get("missing") is None


async def test_service_runs_on_postgres_with_checkpoints(database, mini_settings, project_dir):
    mini_settings.store = "postgres"
    mini_settings.database_url = database.url
    mini_settings.database_schema = database.schema
    mini_settings.default_provider = "fake"
    fake = FakeProvider(structured_texts=[GOOD_HINT])
    (project_dir / "stage1.ok").write_text("")

    with TestClient(create_app(mini_settings, providers={"fake": fake})) as client:
        assert client.get("/health").json()["store"] == "postgres"
        project = client.post("/api/projects", json={"name": "p", "root": str(project_dir)}).json()
        status = client.post(f"/api/projects/{project['id']}/run").json()
        assert status["outcome"] == "paused"
        assert status["opened"] == "2-second"

    # A new service process over the same database resumes the paused run.
    with TestClient(create_app(mini_settings, providers={"fake": fake})) as client:
        history = client.get(f"/api/projects/{project['id']}/run").json()
        assert history["status"]["outcome"] == "paused"
        assert history["status"]["checkpoints"] >= 2
        status = client.post(f"/api/projects/{project['id']}/run").json()
        assert status["outcome"] == "failed"
        assert status["hint"]["task"] == "second-task"
        assert client.get(f"/api/projects/{project['id']}").json()["current_stage"] == "2-second"
