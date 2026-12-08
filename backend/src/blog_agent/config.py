"""Environment-driven settings. Everything environment-specific comes from `.env`."""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    database_url: str
    models_file: Path
    tavily_api_key: SecretStr
    crawl_farm_url: str
    crawl_farm_key: SecretStr
    tone_samples_dir: Path
    app_env: Literal["dev", "prod"] = "dev"


def load_settings() -> EnvSettings:
    """Read `<repo root>/.env`, then the process environment (which wins)."""
    return EnvSettings()
