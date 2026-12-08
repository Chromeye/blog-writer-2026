import pytest
from pydantic import ValidationError

from blog_agent.config import EnvSettings, load_settings


def test_settings_read_env(monkeypatch, tmp_path):
    for k, v in {"DATABASE_URL": "postgresql://u:p@localhost:5433/blog",
                 "MODELS_FILE": str(tmp_path / "models.json"),
                 "TAVILY_API_KEY": "t", "CRAWL_FARM_URL": "https://relay.example/fetch-html",
                 "CRAWL_FARM_KEY": "k", "TONE_SAMPLES_DIR": str(tmp_path)}.items():
        monkeypatch.setenv(k, v)
    s = load_settings()
    assert s.crawl_farm_url == "https://relay.example/fetch-html"
    assert s.crawl_farm_key.get_secret_value() == "k"
    assert s.app_env == "dev"


def test_settings_missing_var_names_it(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    with pytest.raises(ValidationError, match="tavily_api_key"):
        EnvSettings(_env_file=None)
