"""Live API check: one article through the real stack to the plan gate.

Spends real model tokens and Tavily credit, so it needs `RUN_LIVE=1`:
`RUN_LIVE=1 uv run pytest -m live tests/api/test_live_api.py -q`.
Uses `TEST_DATABASE_URL` only, never `DATABASE_URL`.
"""

import asyncio
import os
import time
from contextlib import asynccontextmanager

import httpx
import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.conninfo import conninfo_to_dict

from blog_agent.api.app import create_app
from blog_agent.api.deps import AppDeps
from blog_agent.config import load_env_file, load_settings
from blog_agent.db.migrate import migrate
from blog_agent.db.repo import Repo
from blog_agent.factory import build_context
from blog_agent.graph.build import build_graph
from blog_agent.llm.registry import load_models
from blog_agent.persistence import open_pool
from blog_agent.runs.events import EventBus
from blog_agent.runs.manager import RunManager
from blog_agent.tone import ToneLibrary

WAIT_S = 15 * 60


@asynccontextmanager
async def _live_deps(database_url: str):
    """Like `open_app_deps`, but on the test database."""
    env = load_settings()
    models = load_models(env.models_file)
    # Never truncate anything but a test database. (The URL itself is never printed.)
    dbname = conninfo_to_dict(database_url).get("dbname") or ""
    assert dbname.endswith("_test"), "TEST_DATABASE_URL must name a *_test database"
    async with open_pool(database_url) as pool:
        await migrate(pool)
        async with pool.connection() as conn:
            await conn.execute(
                "TRUNCATE articles, chat_messages, settings, llm_calls "
                "RESTART IDENTITY CASCADE"
            )
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
        repo, bus = Repo(pool), EventBus()
        manager = RunManager(
            build_graph(saver),
            repo,
            bus,
            lambda params, choice: build_context(env, params, choice, models),
            models,
            env.max_concurrent_runs,
        )
        try:
            yield AppDeps(
                models=models,
                tone=ToneLibrary(env.tone_samples_dir),
                repo=repo,
                bus=bus,
                manager=manager,
            )
        finally:
            await manager.shutdown()


@pytest.mark.live
@pytest.mark.pg
async def test_live_article_reaches_plan_approval():
    load_env_file()
    database_url = os.environ["TEST_DATABASE_URL"]
    app = create_app(lambda: _live_deps(database_url))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            company = (await client.get("/api/companies")).json()[0]
            created = await client.post(
                "/api/articles",
                json={
                    "topic": "latest open-source video codecs",
                    "company": company,
                    "author": "live test",
                },
            )
            assert created.status_code == 201, created.text
            article_id = created.json()["id"]
            deadline = time.monotonic() + WAIT_S
            article = created.json()
            while time.monotonic() < deadline:
                article = (await client.get(f"/api/articles/{article_id}")).json()[
                    "article"
                ]
                if article["status"] in ("needs_input", "failed", "cancelled"):
                    break
                await asyncio.sleep(5)
            assert article["status"] == "needs_input", article.get("error")
            assert article["pending_interrupt"]["kind"] == "plan_approval"
            assert article["plan_md"].strip()
