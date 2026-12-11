"""The FastAPI app factory."""

import os
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from blog_agent.api import articles, events, meta, settings
from blog_agent.api.deps import AppDeps, open_app_deps
from blog_agent.config import load_env_file


def create_app(
    open_deps: Callable[[], AbstractAsyncContextManager[AppDeps]] = open_app_deps,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_deps() as deps:
            app.state.deps = deps
            yield

    app = FastAPI(title="Blog Agent", lifespan=lifespan)
    if os.environ.get("APP_ENV", "dev") == "dev":
        app.add_middleware(
            CORSMiddleware,
            # Any port: `next dev` moves to 3001+ when 3000 is taken.
            allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
            allow_methods=["*"],
            allow_headers=["*"],
        )
    for module in (settings, meta, articles, events):
        app.include_router(module.router, prefix="/api")
    return app


_app: FastAPI | None = None


def __getattr__(name: str) -> FastAPI:
    """Lazy `app` for `uvicorn blog_agent.api.app:app`: importing the module has no
    side effects; the first access loads `.env` and builds the app."""
    global _app
    if name != "app":
        raise AttributeError(name)
    if _app is None:
        load_env_file()
        _app = create_app()
    return _app
