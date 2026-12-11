"""Model registry read from models.json (see docs/models-json.md)."""

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from blog_agent.llm.types import Effort, Role, ThinkingControl, Usage


class RegistryError(Exception):
    """models.json is invalid or a model could not be resolved."""


class ModelEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    provider: Literal["openai_compatible", "anthropic"]
    model: str
    base_url: str | None = None
    platform: Literal["api", "bedrock"] = "api"
    aws_region: str | None = None
    api_key_env: str | None = None
    local: bool = False
    use_for: list[Literal["thinking", "fast"]] = ["thinking", "fast"]
    enabled: bool = True
    thinking_control: ThinkingControl = "none"
    effort_thinking: Effort = "medium"
    effort_fast: Effort = "low"
    max_tokens_thinking: int = 30000
    max_tokens_fast: int = 10000
    # The request field that carries the output limit (openai_compatible only).
    # Local servers want max_tokens; OpenAI's newer models refuse it.
    max_tokens_field: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    timeout_s: float = 1800
    temperature_thinking: float | None = None
    temperature_fast: float | None = None
    # USD per million tokens. Required for cloud models (local=false).
    price_in_per_mtok: float | None = Field(None, ge=0)
    price_out_per_mtok: float | None = Field(None, ge=0)

    @model_validator(mode="after")
    def _check_provider_rules(self) -> "ModelEntry":
        if not self.local and (
            self.price_in_per_mtok is None or self.price_out_per_mtok is None
        ):
            raise ValueError(
                "price_in_per_mtok and price_out_per_mtok are required for a cloud model (local=false)"
            )
        if self.provider == "openai_compatible":
            if not self.base_url:
                raise ValueError("base_url is required for provider openai_compatible")
            if self.thinking_control == "anthropic_effort":
                raise ValueError(
                    "thinking_control anthropic_effort needs provider anthropic"
                )
        else:
            if self.thinking_control not in ("anthropic_effort", "none"):
                raise ValueError(
                    f"thinking_control {self.thinking_control} is not allowed for provider anthropic"
                )
            if self.platform == "bedrock" and not self.aws_region:
                raise ValueError("aws_region is required for platform bedrock")
        return self


def call_cost(entry: ModelEntry, usage: Usage) -> float:
    """USD for one call; 0.0 for a model without prices (local)."""
    if entry.price_in_per_mtok is None or entry.price_out_per_mtok is None:
        return 0.0
    return (
        usage.input_tokens * entry.price_in_per_mtok
        + usage.output_tokens * entry.price_out_per_mtok
    ) / 1_000_000


@dataclass(frozen=True)
class ModelChoice:
    thinking_model: str
    fast_model: str


_VAR = re.compile(r"\$\{([^}]*)\}")


def _expand(value: Any, env: Mapping[str, str], entry_id: str) -> Any:
    if isinstance(value, str):

        def sub(m: re.Match[str]) -> str:
            name = m.group(1)
            if name not in env:
                raise RegistryError(
                    f"model {entry_id}: environment variable {name} is not set"
                )
            return env[name]

        return _VAR.sub(sub, value)
    if isinstance(value, list):
        return [_expand(v, env, entry_id) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v, env, entry_id) for k, v in value.items()}
    return value


def _format_errors(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors(include_input=False, include_url=False):
        loc = ".".join(str(p) for p in err["loc"])
        msg = err["msg"].removeprefix("Value error, ")
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts)


def load_models(
    path: Path, env: Mapping[str, str] = os.environ
) -> dict[str, ModelEntry]:
    try:
        raw = json.loads(Path(path).read_text())
    except OSError as exc:
        raise RegistryError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise RegistryError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("models"), list):
        raise RegistryError(f'{path} must be an object with a "models" list')

    seen: set[str] = set()
    models: dict[str, ModelEntry] = {}
    for i, item in enumerate(raw["models"]):
        if not isinstance(item, dict):
            raise RegistryError(f"models[{i}] in {path} must be an object")
        entry_id = item.get("id")
        if not isinstance(entry_id, str) or not entry_id:
            raise RegistryError(f"models[{i}] in {path} has no string id")
        if entry_id in seen:
            raise RegistryError(f"duplicate model id: {entry_id}")
        seen.add(entry_id)
        if item.get("enabled", True) is False:
            continue
        expanded = _expand(item, env, entry_id)
        try:
            entry = ModelEntry.model_validate(expanded)
        except ValidationError as exc:
            raise RegistryError(f"model {entry_id}: {_format_errors(exc)}") from exc
        if entry.api_key_env and entry.api_key_env not in env:
            raise RegistryError(
                f"model {entry_id}: api_key_env {entry.api_key_env} is not set in the environment"
            )
        models[entry_id] = entry
    if not models:
        raise RegistryError(f"no enabled models in {path}")
    return models


def default_choice(models: dict[str, ModelEntry]) -> ModelChoice:
    def pick(slot: Literal["thinking", "fast"]) -> str:
        listed = [m for m in models.values() if slot in m.use_for]
        for m in listed:
            if m.local:
                return m.id
        if listed:
            return listed[0].id
        raise RegistryError(f"no model is listed for use_for {slot}")

    return ModelChoice(thinking_model=pick("thinking"), fast_model=pick("fast"))


# Per role: which Settings slot supplies the model, and whether it thinks by default.
# The writer runs on the thinking model without thinking: the local model spent its
# whole thinking budget before writing any of the article (2026-12-09).
_ROLES: dict[Role, tuple[Literal["thinking", "fast"], bool]] = {
    "query_gen": ("fast", False),
    "query_select": ("fast", False),
    "router": ("fast", False),
    "analyser": ("thinking", True),
    "writer": ("thinking", False),
    "validator": ("thinking", True),
}


def resolve(
    role: Role, choice: ModelChoice, models: dict[str, ModelEntry]
) -> tuple[ModelEntry, bool]:
    """The model for a role, and whether it thinks by default."""
    slot, thinking = _ROLES[role]
    model_id = choice.thinking_model if slot == "thinking" else choice.fast_model
    entry = models.get(model_id)
    if entry is None:
        raise RegistryError(f"unknown model: {model_id}")
    return entry, thinking
