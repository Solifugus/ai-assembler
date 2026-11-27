"""Postgres: one connection pool and the schema migrations.

The schema is plain SQL under `migrations/`, numbered, applied in order inside a
transaction each and recorded in `schema_migrations`. Postgres DDL is transactional,
so a failed migration leaves nothing behind. See docs/design.md §5.1 and §6.
"""

from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from assembler import log

logger = log.get(__name__)

CONNECT_TIMEOUT_SECONDS = 5.0


class Database:
    """A pool shared by the project store and the LangGraph checkpointer.

    Connections are autocommit with no prepared statements and dict rows, which is what
    the checkpointer requires; our own multi-statement writes open explicit transactions.
    """

    def __init__(self, url: str, migrations_dir: Path, schema: str | None = None) -> None:
        self.url = url
        self.migrations_dir = migrations_dir
        self.schema = schema
        kwargs = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}
        if schema:
            # The test schema first, then public, where the pgvector extension lives.
            kwargs["options"] = f"-c search_path={schema},public"
        self.pool = AsyncConnectionPool(
            url, open=False, min_size=1, max_size=5, kwargs=kwargs, timeout=CONNECT_TIMEOUT_SECONDS
        )

    async def open(self) -> None:
        await self.pool.open(wait=True, timeout=CONNECT_TIMEOUT_SECONDS)
        if self.schema:
            async with self.pool.connection() as conn:
                await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"')

    async def close(self) -> None:
        await self.pool.close()

    def connection(self):
        return self.pool.connection()

    async def migrate(self) -> list[str]:
        """Applies every migration not yet recorded; returns the names applied."""
        applied: list[str] = []
        async with self.pool.connection() as conn:
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "name text PRIMARY KEY, applied timestamptz NOT NULL DEFAULT now())"
            )
            rows = await (await conn.execute("SELECT name FROM schema_migrations")).fetchall()
            done = {r["name"] for r in rows}
            for path in sorted(self.migrations_dir.glob("*.sql")):
                if path.name in done:
                    continue
                async with conn.transaction():
                    # Several statements in one file: must not go through a prepared statement.
                    await conn.execute(path.read_text(), prepare=False)
                    await conn.execute(
                        "INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,)
                    )
                logger.info("migration applied: %s", path.name)
                applied.append(path.name)
        return applied
