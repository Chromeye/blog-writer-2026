import os

import psycopg
import pytest
import pytest_asyncio
from dotenv import dotenv_values
from psycopg.conninfo import conninfo_to_dict

from blog_agent.config import REPO_ROOT

_KEY = "TEST_DATABASE_URL"


def _test_database_url() -> str | None:
    """The test database URL from the environment, else from the repo's `.env`.

    Only that one key is read from the file; the rest of `.env` stays out of tests.
    """
    if not os.environ.get(_KEY):
        value = dotenv_values(REPO_ROOT / ".env").get(_KEY)
        if value:
            os.environ[_KEY] = value
    return os.environ.get(_KEY) or None


def _unreachable(url: str) -> str | None:
    """None if the database answers, else the error's type (never the URL)."""
    try:
        with psycopg.connect(url, connect_timeout=3):
            return None
    except Exception as exc:  # noqa: BLE001 - any failure means "skip the pg tests"
        return type(exc).__name__


def pytest_collection_modifyitems(config, items):
    """Skip Postgres tests unless a test database is configured and reachable."""
    pg_items = [item for item in items if "pg" in item.keywords]
    if not pg_items:
        return
    url = _test_database_url()
    if url is not None and not str(conninfo_to_dict(url).get("dbname", "")).endswith(
        "_test"
    ):
        # Guards the real database: tests drop and create threads freely.
        raise pytest.UsageError(f"{_KEY} must name a database ending in _test")
    if url is None:
        reason = f"{_KEY} is not set"
    elif (error := _unreachable(url)) is not None:
        reason = f"test database unreachable ({error})"
    else:
        return
    skip = pytest.mark.skip(reason=reason)
    for item in pg_items:
        item.add_marker(skip)


@pytest_asyncio.fixture
async def pool():
    """A migrated, emptied pool on the test database (use with the `pg` mark)."""
    from blog_agent.db.migrate import migrate
    from blog_agent.persistence import open_pool

    async with open_pool(os.environ[_KEY]) as p:
        await migrate(p)
        async with p.connection() as conn:
            await conn.execute(
                "TRUNCATE articles, chat_messages, settings, llm_calls RESTART IDENTITY CASCADE"
            )
        yield p
