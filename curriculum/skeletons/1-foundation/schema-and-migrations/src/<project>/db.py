"""The connection pool and the SQL migration runner.

Stage 1, task "Put the schema under migration" (lesson 1, §4). One async pool for the
process (psycopg_pool.AsyncConnectionPool), opened at start and closed at stop, with a
timeout on acquiring a connection. `migrate()` reads `migrations/*.sql` in order, skips
the names already in `schema_migrations`, and applies each remaining file in its own
transaction, recording the name in the same transaction.

To write:
- `open()` creates and opens the pool; `close()` closes it.
- `migrate()` returns the names it applied, in order. Applying twice applies nothing
  the second time.
- Every query goes through `connection()`, so one place owns the pool.

The tests in tests/test_db.py need Postgres: set TEST_DATABASE_URL to a database you
can drop tables in (the assembler's compose Postgres on 5433 with a database of your
own will do). Without it they skip, except the one that checks a migration file exists.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from psycopg import AsyncConnection


class Database:
    def __init__(self, url: str, migrations_dir: Path) -> None:
        self.url = url
        self.migrations_dir = migrations_dir

    async def open(self) -> None:
        raise NotImplementedError("stage 1: open the pool")

    async def close(self) -> None:
        raise NotImplementedError("stage 1: close the pool")

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[AsyncConnection]:
        raise NotImplementedError("stage 1: a connection from the pool, with a timeout")
        yield  # keeps the generator shape for the type checker; remove when written

    async def migrate(self) -> list[str]:
        """Apply the pending migrations in order; return the names applied."""
        raise NotImplementedError("stage 1: read, skip applied, apply each in a transaction")
