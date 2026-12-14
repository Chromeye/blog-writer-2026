from datetime import UTC, datetime

import pytest

from blog_agent.api.app import create_app

pytestmark = pytest.mark.pg


async def test_models_companies_health(make_client):
    async with make_client() as (c, _deps):
        assert [m["id"] for m in (await c.get("/api/models")).json()] == [
            "think-a",
            "fast-a",
        ]
        assert (await c.get("/api/companies")).json() == ["chromeye", "streameye"]
        assert (await c.get("/api/health")).json() == {"status": "ok"}


async def test_health_reports_db_down_without_detail(make_client):
    async with make_client() as (c, deps):

        async def boom():
            raise RuntimeError("postgres://secret-host/db")

        deps.repo.ping = boom
        r = await c.get("/api/health")
        assert r.status_code == 503
        assert r.json() == {"status": "db_unreachable"}
        assert "secret" not in r.text


def _preflight(app, origin):
    """Send a CORS preflight; the middleware answers it without the lifespan or a route."""
    from starlette.testclient import TestClient

    return TestClient(app).options(
        "/api/articles",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:4321",
    ],
)
@pytest.mark.parametrize("env", ["dev", None])
def test_cors_allows_any_local_port_in_dev(monkeypatch, env, origin):
    if env is None:
        monkeypatch.delenv("APP_ENV", raising=False)
    else:
        monkeypatch.setenv("APP_ENV", env)
    r = _preflight(create_app(), origin)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == origin


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost",
        "https://localhost:3000",
        "http://localhost:3000.evil.example",
        "http://evil.example:3000",
        "http://192.0.2.10:3000",
    ],
)
def test_cors_refuses_other_origins_in_dev(monkeypatch, origin):
    monkeypatch.setenv("APP_ENV", "dev")
    r = _preflight(create_app(), origin)
    assert "access-control-allow-origin" not in r.headers


def test_cors_off_in_prod(monkeypatch):
    from fastapi.middleware.cors import CORSMiddleware

    monkeypatch.setenv("APP_ENV", "prod")
    app = create_app()
    assert not [m for m in app.user_middleware if m.cls is CORSMiddleware]
    assert (
        "access-control-allow-origin"
        not in _preflight(app, "http://localhost:3000").headers
    )


_NO_ENV_LOAD = """
import blog_agent.config as cfg

def _boom(*args, **kwargs):
    raise RuntimeError("env loaded")

cfg.load_env_file = _boom  # before anything binds it
import blog_agent.api.app as m

m.create_app(lambda: None)
print("ok")
"""


def test_import_and_create_app_leave_env_alone():
    import subprocess
    import sys
    from pathlib import Path

    backend = Path(__file__).resolve().parents[2]
    r = subprocess.run(
        [sys.executable, "-I", "-c", _NO_ENV_LOAD],
        cwd=backend,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    # Messages exclude stdout/stderr: they could carry environment details.
    assert r.returncode == 0, "importing or create_app() loaded the env or failed"
    assert r.stdout.strip().endswith("ok")
    assert "RuntimeError" not in r.stderr


def test_lazy_app_loads_env_once(monkeypatch):
    from blog_agent.api import app as app_module

    calls = []
    monkeypatch.setattr(app_module, "load_env_file", lambda: calls.append(1))
    monkeypatch.setattr(app_module, "_app", None)
    first = app_module.app
    assert app_module.app is first and calls == [1]


@pytest.mark.parametrize(
    "month", ["2026-12\n", "0000-01", "1999-12", "2026-00", "2026-1"]
)
async def test_usage_rejects_bad_month(make_client, month):
    async with make_client() as (c, _deps):
        assert (await c.get("/api/usage", params={"month": month})).status_code == 422


async def test_open_app_deps_wires_real_services(monkeypatch, tmp_path, tone_dir, pool):
    """The production wiring on the test database, with a local-only models file."""
    import os

    from blog_agent.api import deps as deps_module
    from blog_agent.db.repo import Repo

    models_file = tmp_path / "models.json"
    models_file.write_text(
        '{"models": [{"id": "m1", "label": "M1", "provider": "openai_compatible",'
        ' "base_url": "http://llm.invalid/v1", "model": "m", "local": true}]}'
    )
    # The repo's .env must not leak into the test process: no-op the file load.
    monkeypatch.setattr(deps_module, "load_env_file", lambda: None)
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    monkeypatch.setenv("MODELS_FILE", str(models_file))
    monkeypatch.setenv("TONE_SAMPLES_DIR", str(tone_dir))
    monkeypatch.setenv("TAVILY_API_KEY", "x")
    monkeypatch.setenv("CRAWL_FARM_URL", "http://farm.invalid")
    monkeypatch.setenv("CRAWL_FARM_KEY", "x")
    monkeypatch.setenv("MAX_CONCURRENT_RUNS", "1")
    monkeypatch.setenv("MONTHLY_SPEND_CAP_USD", "25")

    # A row left "running" by a previous process is failed by recover().
    repo = Repo(pool)
    from blog_agent.llm.registry import ModelChoice

    art = await repo.create_article("t", "streameye", "", ModelChoice("m1", "m1"))
    async with deps_module.open_app_deps() as deps:
        assert list(deps.models) == ["m1"]
        assert deps.tone.companies() == ["chromeye", "streameye"]
        assert deps.manager.spend_cap == 25.0
        await deps.repo.ping()
        got = await deps.repo.get_article(art.id)
        assert got is not None and got.status == "failed"


async def spend(deps, amount):
    from blog_agent.llm.registry import ModelChoice

    a = await deps.repo.create_article(
        "t", "streameye", "", ModelChoice("think-a", "fast-a")
    )
    await deps.repo.add_llm_call(a.id, "writer", "think-a", 1, 1, amount)


async def test_budget_without_a_cap(make_client):
    async with make_client() as (c, deps):
        await spend(deps, 41.3)
        b = (await c.get("/api/budget")).json()
        now = datetime.now(UTC)
        assert b == {
            "month": f"{now.year:04d}-{now.month:02d}",
            "spent_usd": pytest.approx(41.3),
            "cap_usd": None,
            "state": "none",
        }


@pytest.mark.parametrize(
    ("spent", "state"), [(10.0, "ok"), (41.3, "warning"), (50.0, "reached")]
)
async def test_budget_states(make_client, spent, state):
    async with make_client(spend_cap=50.0) as (c, deps):
        await spend(deps, spent)
        b = (await c.get("/api/budget")).json()
        assert (b["state"], b["cap_usd"]) == (state, 50.0)
        assert b["spent_usd"] == pytest.approx(spent)


async def test_budget_is_in_the_openapi_schema(make_client):
    async with make_client() as (c, _deps):
        schema = (await c.get("/openapi.json")).json()
        assert "get" in schema["paths"]["/api/budget"]
        assert "BudgetReport" in schema["components"]["schemas"]
