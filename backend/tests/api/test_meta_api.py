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


def _cors_origins(app):
    from fastapi.middleware.cors import CORSMiddleware

    return [
        m.kwargs["allow_origins"]
        for m in app.user_middleware
        if m.cls is CORSMiddleware
    ]


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ("prod", []),
        ("dev", [["http://localhost:3000"]]),
        (None, [["http://localhost:3000"]]),
    ],
)
def test_cors_only_in_dev(monkeypatch, env, expected):
    if env is None:
        monkeypatch.delenv("APP_ENV", raising=False)
    else:
        monkeypatch.setenv("APP_ENV", env)
    assert _cors_origins(create_app()) == expected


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

    # A row left "running" by a previous process is failed by recover().
    repo = Repo(pool)
    from blog_agent.llm.registry import ModelChoice

    art = await repo.create_article("t", "streameye", "", ModelChoice("m1", "m1"))
    async with deps_module.open_app_deps() as deps:
        assert list(deps.models) == ["m1"]
        assert deps.tone.companies() == ["chromeye", "streameye"]
        await deps.repo.ping()
        got = await deps.repo.get_article(art.id)
        assert got is not None and got.status == "failed"
