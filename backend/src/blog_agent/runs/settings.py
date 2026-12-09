"""App settings: the models and run limits a user can change."""

import dataclasses
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from blog_agent.graph.context import RunParams
from blog_agent.llm.registry import ModelEntry, default_choice


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    thinking_model: str
    fast_model: str
    word_target: int = Field(2000, ge=300, le=6000)
    doc_relevance_cutoff: float = Field(0.5, ge=0.1, le=0.95)
    max_cycles: int = Field(3, ge=1, le=6)
    max_feedback_cycles: int = Field(2, ge=0, le=5)
    max_results: int = Field(2, ge=1, le=10)
    max_doc_chars: int = Field(12000, ge=2000, le=50000)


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


def check_models(s: AppSettings, models: dict[str, ModelEntry]) -> None:
    for name, slot, model_id in (
        ("thinking_model", "thinking", s.thinking_model),
        ("fast_model", "fast", s.fast_model),
    ):
        if not _usable(models, model_id, slot):  # type: ignore[arg-type]
            raise ValueError(f"{name} {model_id} is not an enabled {slot} model")


def settings_from_data(
    data: dict | None, models: dict[str, ModelEntry]
) -> AppSettings:
    defaults = default_settings(models)
    if not data:
        return defaults
    merged = dict(data)
    for name, slot in (("thinking_model", "thinking"), ("fast_model", "fast")):
        if not _usable(models, merged.get(name), slot):  # type: ignore[arg-type]
            merged[name] = getattr(defaults, name)
    try:
        return AppSettings(**merged)
    except (ValidationError, TypeError):
        return defaults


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
