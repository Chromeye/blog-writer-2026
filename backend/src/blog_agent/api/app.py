"""The FastAPI app factory."""

import os
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from blog_agent.api import meta, settings
from blog_agent.api.deps import AppDeps, open_app_deps
from blog_agent.config import load_env_file


def create_app(
    open_deps: Callable[[], AbstractAsyncContextManager[AppDeps]] = open_app_deps,
) -> FastAPI:
    load_env_file()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_deps() as deps:
            app.state.deps = deps
            yield

    app = FastAPI(title="Blog Agent", lifespan=lifespan)
    if os.environ.get("APP_ENV", "dev") == "dev":
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["http://localhost:3000"],
            allow_methods=["*"],
            allow_headers=["*"],
        )
    for module in (settings, meta):
        app.include_router(module.router, prefix="/api")
    return app


app = create_app()
