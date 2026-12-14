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


def skip_live_items(items, environ=os.environ) -> None:
    """Skip every `live` test unless RUN_LIVE=1: live tests spend real credit."""
    if environ.get("RUN_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="live test: set RUN_LIVE=1 to run it")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


def pytest_collection_modifyitems(config, items):
    """Skip live tests without RUN_LIVE=1; skip pg tests without a reachable test DB."""
    skip_live_items(items)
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


@pytest_asyncio.fixture
async def graph(pool):
    """The app graph on a Postgres checkpointer that shares the test pool."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    from blog_agent.graph.build import build_graph

    saver = AsyncPostgresSaver(pool)
    await saver.setup()
    return build_graph(saver)


@pytest_asyncio.fixture
async def make_manager(pool, graph):
    """Factory: `make_manager(llm_script, *, llm=None, search=None, max_concurrent=2,
    models=None, spend_cap=None)` -> `(manager, repo, bus)`.

    One FakeLLM (or `llm`) and one search fake per manager, shared by every run of
    it, so a resumed run continues the script instead of replaying it. Every manager
    is shut down at teardown, before the pool closes.
    """
    from blog_agent.db.repo import Repo
    from blog_agent.llm.registry import RegistryError
    from blog_agent.runs.events import EventBus
    from blog_agent.runs.manager import RunManager
    from tests.fakes import FakeLLM, FakeSearch, ep, good_hit, make_ctx

    managers = []

    def make(
        llm_script=None,
        *,
        llm=None,
        search=None,
        max_concurrent=2,
        models=None,
        spend_cap=None,
    ):
        if models is None:
            models = {
                "think-a": ep("think-a", use_for=["thinking"]),
                "fast-a": ep("fast-a", use_for=["fast"]),
            }
        the_llm = llm if llm is not None else FakeLLM(llm_script or {})
        the_search = search if search is not None else FakeSearch([[good_hit()]])

        def context_for(params, choice):
            for model_id in (choice.thinking_model, choice.fast_model):
                if model_id not in models:
                    raise RegistryError(f"unknown model: {model_id}")
            return make_ctx(params=params, llm=the_llm, search=the_search)

        repo, bus = Repo(pool), EventBus()
        manager = RunManager(
            graph, repo, bus, context_for, models, max_concurrent, spend_cap=spend_cap
        )
        managers.append(manager)
        return manager, repo, bus

    yield make
    for manager in managers:
        await manager.shutdown()
