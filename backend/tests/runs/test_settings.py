import pytest

from blog_agent.graph.context import RunParams
from blog_agent.runs.settings import (
    AppSettings,
    check_models,
    default_settings,
    run_params,
    settings_from_data,
)
from tests.fakes import ep


def test_numeric_defaults_match_run_params():
    s, p = AppSettings(thinking_model="a", fast_model="b"), RunParams()
    assert (
        s.word_target,
        s.doc_relevance_cutoff,
        s.max_cycles,
        s.max_feedback_cycles,
        s.max_results,
        s.max_doc_chars,
    ) == (
        p.word_target,
        p.doc_relevance_cutoff,
        p.max_cycles,
        p.max_feedback_cycles,
        p.max_results,
        p.max_doc_chars,
    )


def test_run_params_carries_settings():
    p = run_params(
        AppSettings(thinking_model="a", fast_model="b", word_target=1500, max_cycles=2)
    )
    assert (p.word_target, p.max_cycles, p.instructions) == (
        1500,
        2,
        RunParams().instructions,
    )


def test_check_models_rejects_unknown_and_wrong_slot():
    models = {"t": ep("t", use_for=["thinking"]), "f": ep("f", use_for=["fast"])}
    check_models(AppSettings(thinking_model="t", fast_model="f"), models)
    with pytest.raises(ValueError, match="thinking_model f"):
        check_models(AppSettings(thinking_model="f", fast_model="f"), models)
    with pytest.raises(ValueError, match="fast_model gone"):
        check_models(AppSettings(thinking_model="t", fast_model="gone"), models)


def test_settings_from_data_falls_back():
    models = {"t": ep("t", local=True)}
    assert settings_from_data(None, models) == default_settings(models)
    assert settings_from_data({"word_target": "lots"}, models) == default_settings(
        models
    )
    s = settings_from_data(
        {"thinking_model": "gone", "fast_model": "t", "word_target": 1500}, models
    )
    assert (s.thinking_model, s.word_target) == ("t", 1500)


def test_settings_from_data_keeps_valid_fields_and_drops_bad_ones():
    models = {"t": ep("t", local=True)}
    s = settings_from_data(
        {
            "word_target": "lots",  # invalid: default
            "max_cycles": 4,  # valid: kept
            "removed_field": 1,  # unknown: dropped
            "doc_relevance_cutoff": 7.0,  # out of range: default
            "max_results": 5,
        },
        models,
    )
    assert (s.word_target, s.max_cycles, s.max_results) == (2000, 4, 5)
    assert s.doc_relevance_cutoff == default_settings(models).doc_relevance_cutoff
