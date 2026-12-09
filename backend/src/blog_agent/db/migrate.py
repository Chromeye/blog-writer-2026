"""Plain-SQL migrations: `migrations/NNNN_*.sql`, applied in order, once each."""

import re
from pathlib import Path

from psycopg import AsyncClientCursor
from psycopg_pool import AsyncConnectionPool

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_LOCK_KEY = 726_001  # arbitrary app-wide advisory lock id
_NAME = re.compile(r"^(\d+)_.*\.sql$")


def _migration_files() -> list[tuple[int, Path]]:
    found = []
    for path in MIGRATIONS_DIR.glob("*.sql"):
        m = _NAME.match(path.name)
        if m:
            found.append((int(m.group(1)), path))
    return sorted(found)


async def migrate(pool: AsyncConnectionPool) -> int:
    """Apply pending migrations; return the current schema version.

    All pending files run in ONE transaction, together with their version bumps,
    under an advisory lock so two processes cannot migrate at once.
    """
    async with pool.connection() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS app_schema_version (version integer NOT NULL)"
        )
        cur = await conn.execute("SELECT max(version) AS v FROM app_schema_version")
        row = await cur.fetchone()
        current = (row["v"] if row else None) or 0
        for number, path in _migration_files():
            if number <= current:
                continue
            # simple-query protocol: a file holds several statements
            async with AsyncClientCursor(conn) as cur:
                await cur.execute(path.read_text())
            await conn.execute("DELETE FROM app_schema_version")
            await conn.execute(
                "INSERT INTO app_schema_version (version) VALUES (%s)", (number,)
            )
            current = number
    return current
