import os

import pytest
from pydantic import ValidationError

from blog_agent.config import EnvSettings, load_env_file, load_settings


def test_settings_read_env(monkeypatch, tmp_path):
    for k, v in {
        "DATABASE_URL": "postgresql://u:p@localhost:5433/blog",
        "MODELS_FILE": str(tmp_path / "models.json"),
        "TAVILY_API_KEY": "t",
        "CRAWL_FARM_URL": "https://relay.example/fetch-html",
        "CRAWL_FARM_KEY": "k",
        "TONE_SAMPLES_DIR": str(tmp_path),
    }.items():
        monkeypatch.setenv(k, v)
    s = load_settings()
    assert s.crawl_farm_url == "https://relay.example/fetch-html"
    assert s.crawl_farm_key.get_secret_value() == "k"
    assert s.app_env == "dev"
    assert s.max_concurrent_runs == 2


def test_settings_missing_var_names_it(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    with pytest.raises(ValidationError, match="tavily_api_key"):
        EnvSettings(_env_file=None)


def test_load_env_file_does_not_override(monkeypatch, tmp_path):
    for name in ("BLOG_AGENT_TEST_NEW", "BLOG_AGENT_TEST_SET", "BLOG_AGENT_TEST_EMPTY"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)  # registered, so teardown removes what the loader sets
    monkeypatch.setenv("BLOG_AGENT_TEST_SET", "from-process")
    env = tmp_path / ".env"
    env.write_text(
        "BLOG_AGENT_TEST_NEW=from-file\nBLOG_AGENT_TEST_SET=from-file\n"
        "BLOG_AGENT_TEST_EMPTY=\n"
    )
    load_env_file(env)
    assert os.environ["BLOG_AGENT_TEST_NEW"] == "from-file"
    assert os.environ["BLOG_AGENT_TEST_SET"] == "from-process"
    # Empty lines copied from .env.example stay unset: the Bedrock SDK would take an
    # empty AWS_BEARER_TOKEN_BEDROCK as a key and skip the AWS credential chain.
    assert "BLOG_AGENT_TEST_EMPTY" not in os.environ


def test_load_env_file_missing_is_fine(tmp_path):
    load_env_file(tmp_path / "missing.env")


def test_load_env_file_defaults_to_repo_root():
    import inspect

    from blog_agent.config import REPO_ROOT

    default = inspect.signature(load_env_file).parameters["path"].default
    assert default == REPO_ROOT / ".env"


def test_max_concurrent_runs_must_be_positive(monkeypatch, tmp_path):
    env = {
        "DATABASE_URL": "postgresql://u:p@localhost:5433/blog",
        "MODELS_FILE": str(tmp_path / "models.json"),
        "TAVILY_API_KEY": "t",
        "CRAWL_FARM_URL": "https://relay.example/fetch-html",
        "CRAWL_FARM_KEY": "k",
        "TONE_SAMPLES_DIR": str(tmp_path),
        "MAX_CONCURRENT_RUNS": "0",
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(ValidationError, match="max_concurrent_runs"):
        load_settings()
