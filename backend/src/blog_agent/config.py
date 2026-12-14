"""Environment-driven settings. Everything environment-specific comes from `.env`."""

import os
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import Field, SecretStr, field_validator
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
    max_concurrent_runs: int = Field(2, ge=1)
    # USD per calendar month (UTC) for paid models; None = no cap (runs/budget.py).
    monthly_spend_cap_usd: float | None = Field(None, ge=0)

    @field_validator("monthly_spend_cap_usd", mode="before")
    @classmethod
    def _empty_cap_is_none(cls, value: object) -> object:
        # `MONTHLY_SPEND_CAP_USD=` as shipped in .env.example means "no cap".
        return None if value == "" else value


def load_env_file(path: Path = REPO_ROOT / ".env") -> None:
    """Copy `.env` into `os.environ` for the SDKs that read it (AWS, LangSmith, adapters).

    Variables already set in the process win; a missing file is not an error.
    Empty values (`NAME=`, as in `.env.example`) stay unset: the Bedrock SDK would
    take an empty `AWS_BEARER_TOKEN_BEDROCK` as a key and skip the AWS credential chain.
    """
    for name, value in dotenv_values(path).items():
        if value and name not in os.environ:
            os.environ[name] = value


def load_settings() -> EnvSettings:
    """Read `<repo root>/.env`, then the process environment (which wins)."""
    return EnvSettings()
