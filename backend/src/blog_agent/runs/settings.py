"""App settings: the models and run limits a user can change."""

import dataclasses
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from blog_agent.graph.context import RunParams
from blog_agent.llm.registry import ModelEntry, default_choice

# Defaults live in RunParams (graph/context.py); only the bounds live here.
# validate_default: a RunParams default outside these bounds fails loudly.
_DEFAULTS = RunParams()


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_default=True)

    thinking_model: str
    fast_model: str
    word_target: int = Field(_DEFAULTS.word_target, ge=300, le=6000)
    doc_relevance_cutoff: float = Field(_DEFAULTS.doc_relevance_cutoff, ge=0.1, le=0.95)
    max_cycles: int = Field(_DEFAULTS.max_cycles, ge=1, le=6)
    max_feedback_cycles: int = Field(_DEFAULTS.max_feedback_cycles, ge=0, le=5)
    max_results: int = Field(_DEFAULTS.max_results, ge=1, le=10)
    max_doc_chars: int = Field(_DEFAULTS.max_doc_chars, ge=2000, le=50000)


def default_settings(models: dict[str, ModelEntry]) -> AppSettings:
    choice = default_choice(models)
    return AppSettings(
        thinking_model=choice.thinking_model, fast_model=choice.fast_model
    )


def _usable(
    models: dict[str, ModelEntry], model_id: object, slot: Literal["thinking", "fast"]
) -> bool:
    entry = models.get(model_id) if isinstance(model_id, str) else None
    return entry is not None and slot in entry.use_for


class ModelCheckError(ValueError):
    """A chosen model isn't usable; `field` names the setting."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def check_models(s: AppSettings, models: dict[str, ModelEntry]) -> None:
    for name, slot, model_id in (
        ("thinking_model", "thinking", s.thinking_model),
        ("fast_model", "fast", s.fast_model),
    ):
        if not _usable(models, model_id, slot):  # type: ignore[arg-type]
            raise ModelCheckError(
                name, f"{name} {model_id} is not an enabled {slot} model"
            )


def settings_from_data(data: dict | None, models: dict[str, ModelEntry]) -> AppSettings:
    """Stored settings, field by field: an unknown, invalid or no longer usable value
    falls back to its default and the other fields stay as saved."""
    defaults = default_settings(models)
    if not data:
        return defaults
    base = defaults.model_dump()
    merged = dict(base)
    for name, value in data.items():
        if name not in base:
            continue
        try:
            AppSettings(**{**base, name: value})
        except (ValidationError, TypeError):
            continue
        merged[name] = value
    for name, slot in (("thinking_model", "thinking"), ("fast_model", "fast")):
        if not _usable(models, merged[name], slot):  # type: ignore[arg-type]
            merged[name] = base[name]
    return AppSettings(**merged)


def run_params(s: AppSettings) -> RunParams:
    return dataclasses.replace(
        RunParams(),
        word_target=s.word_target,
        doc_relevance_cutoff=s.doc_relevance_cutoff,
        max_cycles=s.max_cycles,
        max_feedback_cycles=s.max_feedback_cycles,
        max_results=s.max_results,
        max_doc_chars=s.max_doc_chars,
    )
