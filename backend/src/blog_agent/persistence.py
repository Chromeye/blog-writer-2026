"""The Postgres checkpointer: one LangGraph thread per article."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


@asynccontextmanager
async def open_checkpointer(database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    """Open a saver on `database_url` and create or migrate its tables (idempotent)."""
    async with AsyncPostgresSaver.from_conn_string(database_url) as saver:
        await saver.setup()
        yield saver


@asynccontextmanager
async def open_pool(
    database_url: str, max_size: int = 10
) -> AsyncIterator[AsyncConnectionPool]:
    """A shared async pool, with the connection settings `AsyncPostgresSaver` needs."""
    pool = AsyncConnectionPool(
        database_url,
        min_size=1,
        max_size=max_size,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    await pool.open()
    try:
        yield pool
    finally:
        await pool.close()
