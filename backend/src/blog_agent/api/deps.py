"""The API's dependency container and its production wiring."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from blog_agent.config import load_env_file, load_settings
from blog_agent.db.migrate import migrate
from blog_agent.db.repo import Repo
from blog_agent.factory import build_context
from blog_agent.graph.build import build_graph
from blog_agent.llm.registry import ModelEntry, load_models
from blog_agent.persistence import open_pool
from blog_agent.runs.events import EventBus
from blog_agent.runs.manager import RunManager
from blog_agent.tone import ToneLibrary

log = logging.getLogger(__name__)


@dataclass
class AppDeps:
    models: dict[str, ModelEntry]
    tone: ToneLibrary
    repo: Repo
    bus: EventBus
    manager: RunManager


def unprocessable(loc: list[str], msg: str) -> HTTPException:
    """A 422 in FastAPI's own validation shape, so clients see one error type."""
    return HTTPException(
        status_code=422, detail=[{"loc": loc, "msg": msg, "type": "value_error"}]
    )


def get_deps(request: Request) -> AppDeps:
    return request.app.state.deps


Deps = Annotated[AppDeps, Depends(get_deps)]


@asynccontextmanager
async def open_app_deps() -> AsyncIterator[AppDeps]:
    """Production wiring: env, models file, pool, migrations, graph, run manager."""
    load_env_file()
    env = load_settings()
    models = load_models(env.models_file)  # an invalid file fails startup
    async with open_pool(env.database_url) as pool:
        await migrate(pool)
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
        repo, bus = Repo(pool), EventBus()
        tone = ToneLibrary(env.tone_samples_dir)
        if not tone.companies():
            log.warning(
                "No company folders found: TONE_SAMPLES_DIR points at a directory "
                "with no company folders, so no article can be created"
            )
        manager = RunManager(
            build_graph(saver),
            repo,
            bus,
            lambda params, choice: build_context(env, params, choice, models),
            models,
            env.max_concurrent_runs,
            spend_cap=env.monthly_spend_cap_usd,
        )
        try:
            await manager.recover()
            yield AppDeps(
                models=models,
                tone=tone,
                repo=repo,
                bus=bus,
                manager=manager,
            )
        finally:
            await manager.shutdown()
