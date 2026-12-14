from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio


@pytest.fixture
def tone_dir(tmp_path):
    root = tmp_path / "tone"
    for company in ("streameye", "chromeye"):
        (root / company).mkdir(parents=True)
        (root / company / "one.md").write_text(f"# {company} post\n\nBody text.\n")
    return root


@pytest_asyncio.fixture
async def make_deps(make_manager, tone_dir):
    """Factory: `make_deps(llm_script=None, models=None, spend_cap=None)` -> AppDeps
    on the test pool."""
    from blog_agent.api.deps import AppDeps
    from blog_agent.tone import ToneLibrary
    from tests.fakes import ep

    def make(llm_script=None, models=None, spend_cap=None):
        if models is None:
            models = {
                "think-a": ep("think-a", use_for=["thinking"]),
                "fast-a": ep("fast-a", use_for=["fast"]),
            }
        manager, repo, bus = make_manager(
            llm_script, models=models, spend_cap=spend_cap
        )
        return AppDeps(
            models=models,
            tone=ToneLibrary(tone_dir),
            repo=repo,
            bus=bus,
            manager=manager,
        )

    return make


@pytest.fixture
def make_client(make_deps):
    """Factory: `make_client(...)` (args go to `make_deps`) -> async context manager
    yielding `(client, deps)`, with the app's lifespan running."""
    from blog_agent.api.app import create_app

    @asynccontextmanager
    async def make(*args, **kwargs):
        deps = make_deps(*args, **kwargs)

        @asynccontextmanager
        async def _yield():
            yield deps

        app = create_app(lambda: _yield())
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                yield client, deps

    return make


@pytest_asyncio.fixture
async def deps_with_article(make_deps):
    """`(deps, article_id)`: one created, not started, article."""
    from blog_agent.llm.registry import ModelChoice

    deps = make_deps()
    article = await deps.repo.create_article(
        "AI video", "streameye", "Nick", ModelChoice("think-a", "fast-a")
    )
    return deps, article.id
