"""Stage 1: the schema is under migration."""

import os
from pathlib import Path

import pytest

from <project>.db import Database

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def test_the_first_migration_exists_and_is_numbered():
    files = sorted(p.name for p in MIGRATIONS.glob("*.sql"))
    assert files, "write migrations/001_<what>.sql"
    assert files[0].startswith("001_")


@pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL not set")
async def test_migrations_apply_once():
    db = Database(DATABASE_URL, MIGRATIONS)
    await db.open()
    try:
        first = await db.migrate()
        assert first, "the first run applies at least one migration"
        assert await db.migrate() == [], "the second run applies nothing"
        async with db.connection() as conn:
            rows = await (await conn.execute("select name from schema_migrations")).fetchall()
        assert [r[0] for r in rows] == first
    finally:
        await db.close()
