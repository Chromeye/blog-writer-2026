import json
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

from blog_agent.llm import registry
from blog_agent.llm.registry import (
    ModelChoice,
    RegistryError,
    call_cost,
    default_choice,
    load_models,
    resolve,
)
from blog_agent.llm.types import Role, Usage
from tests.fakes import ep

LOCAL = {
    "id": "a",
    "label": "A",
    "provider": "openai_compatible",
    "base_url": "${LOCAL_LLM_URL}",
    "model": "m",
    "local": True,
}
CLAUDE = {
    "id": "c",
    "label": "C",
    "provider": "anthropic",
    "model": "claude-opus-5-5",
    "api_key_env": "ANTHROPIC_API_KEY",
    "thinking_control": "anthropic_effort",
    "price_in_per_mtok": 4,
    "price_out_per_mtok": 20,
}


def write(tmp_path, *entries):
    p = tmp_path / "models.json"
    p.write_text(json.dumps({"models": list(entries)}))
    return p


def test_env_expansion(tmp_path):
    eps = load_models(
        write(tmp_path, LOCAL), env={"LOCAL_LLM_URL": "http://gpu.example:8080/v1"}
    )
    assert eps["a"].base_url == "http://gpu.example:8080/v1"


def test_defaults_match_guide(tmp_path):
    e = load_models(write(tmp_path, LOCAL), env={"LOCAL_LLM_URL": "u"})["a"]
    assert (e.platform, e.enabled, e.thinking_control) == ("api", True, "none")
    assert e.use_for == ["thinking", "fast"]
    assert (e.effort_thinking, e.effort_fast) == ("medium", "low")
    assert (e.max_tokens_thinking, e.max_tokens_fast, e.timeout_s) == (
        30000,
        10000,
        1800,
    )
    assert e.temperature_thinking is None and e.temperature_fast is None


def test_expansion_inside_lists(tmp_path):
    entry = {**LOCAL, "use_for": ["${SLOT}"]}
    eps = load_models(
        write(tmp_path, entry), env={"LOCAL_LLM_URL": "u", "SLOT": "fast"}
    )
    assert eps["a"].use_for == ["fast"]


def test_missing_env_var_is_named(tmp_path):
    with pytest.raises(RegistryError, match="LOCAL_LLM_URL") as ei:
        load_models(write(tmp_path, LOCAL), env={})
    assert "a" in str(ei.value)


def test_missing_api_key_is_named(tmp_path):
    with pytest.raises(RegistryError, match="ANTHROPIC_API_KEY"):
        load_models(write(tmp_path, CLAUDE), env={})


def test_error_never_includes_key_value(tmp_path):
    bad = {**CLAUDE, "modle": "x"}
    with pytest.raises(RegistryError) as ei:
        load_models(write(tmp_path, bad), env={"ANTHROPIC_API_KEY": "sk-secret-value"})
    assert "sk-secret-value" not in str(ei.value)


def test_disabled_entries_skipped(tmp_path):
    off = {**LOCAL, "id": "b", "enabled": False, "base_url": "${NOT_SET}"}
    assert list(
        load_models(write(tmp_path, LOCAL, off), env={"LOCAL_LLM_URL": "u"})
    ) == ["a"]


def test_disabled_entry_needs_no_key(tmp_path):
    off = {**CLAUDE, "enabled": False}
    assert list(
        load_models(write(tmp_path, LOCAL, off), env={"LOCAL_LLM_URL": "u"})
    ) == ["a"]


def test_malformed_json_is_registry_error(tmp_path):
    p = tmp_path / "models.json"
    p.write_text("{not json")
    with pytest.raises(RegistryError, match="invalid JSON"):
        load_models(p, env={})


def test_no_enabled_models(tmp_path):
    p = write(tmp_path, {**LOCAL, "enabled": False})
    with pytest.raises(RegistryError, match="no enabled models in"):
        load_models(p, env={})


def test_file_order_kept(tmp_path):
    b = {**LOCAL, "id": "b"}
    assert list(load_models(write(tmp_path, b, LOCAL), env={"LOCAL_LLM_URL": "u"})) == [
        "b",
        "a",
    ]


def test_duplicate_ids_rejected(tmp_path):
    with pytest.raises(RegistryError, match="duplicate model id: a"):
        load_models(write(tmp_path, LOCAL, LOCAL), env={"LOCAL_LLM_URL": "u"})


def test_unknown_field_rejected(tmp_path):
    with pytest.raises(RegistryError, match="modle"):
        load_models(
            write(tmp_path, {**LOCAL, "modle": "x"}), env={"LOCAL_LLM_URL": "u"}
        )


@pytest.mark.parametrize(
    "entry",
    [
        {k: v for k, v in LOCAL.items() if k != "base_url"},
        {**LOCAL, "thinking_control": "anthropic_effort"},
        {**CLAUDE, "thinking_control": "chat_template_kwargs"},
        {**CLAUDE, "platform": "bedrock"},
    ],
)
def test_provider_rules(tmp_path, entry):
    env = {"LOCAL_LLM_URL": "u", "ANTHROPIC_API_KEY": "k"}
    with pytest.raises(RegistryError, match="model "):
        load_models(write(tmp_path, entry), env=env)


def test_bedrock_with_region_ok(tmp_path):
    entry = {
        **CLAUDE,
        "platform": "bedrock",
        "aws_region": "eu-central-1",
        "api_key_env": None,
    }
    assert load_models(write(tmp_path, entry), env={})["c"].aws_region == "eu-central-1"


def test_example_file_loads(tmp_path):
    example = Path(__file__).resolve().parents[3] / "deploy" / "models.example.json"
    eps = load_models(
        example, env={"LOCAL_LLM_URL": "http://llm.test/v1", "LOCAL_LLM_KEY": "k"}
    )
    assert list(eps) == ["local-qwen"]
    assert eps["local-qwen"].local is True


def test_default_choice_prefers_local():
    ms = {"cloud": ep("cloud", local=False), "gpu": ep("gpu", local=True)}
    assert default_choice(ms) == ModelChoice("gpu", "gpu")


def test_default_choice_per_slot_and_fallback():
    ms = {
        "big": ep("big", use_for=["thinking"]),
        "small": ep("small", use_for=["fast"], local=True),
        "other": ep("other", use_for=["fast"]),
    }
    assert default_choice(ms) == ModelChoice("big", "small")


def test_default_choice_missing_slot():
    with pytest.raises(RegistryError, match="fast"):
        default_choice({"big": ep("big", use_for=["thinking"])})


def test_resolve_roles():
    eps = {"big": ep("big"), "small": ep("small")}
    ch = ModelChoice(thinking_model="big", fast_model="small")
    assert resolve("analyser", ch, eps) == (eps["big"], True)
    assert resolve("validator", ch, eps) == (eps["big"], True)
    assert resolve("router", ch, eps) == (eps["small"], False)


def test_resolve_writer_uses_thinking_model_without_thinking():
    # Local Qwen spent the whole thinking budget before writing a word (2026-12-09).
    eps = {"big": ep("big"), "small": ep("small")}
    ch = ModelChoice(thinking_model="big", fast_model="small")
    assert resolve("writer", ch, eps) == (eps["big"], False)


def test_every_role_has_a_slot_and_thinking_default():
    eps = {"big": ep("big"), "small": ep("small")}
    ch = ModelChoice(thinking_model="big", fast_model="small")
    for role in get_args(Role):
        resolve(role, ch, eps)  # raises KeyError for an unlisted role
    assert set(registry._ROLES) == set(get_args(Role))


def test_resolve_unknown_model():
    with pytest.raises(RegistryError, match="unknown model: nope"):
        resolve("writer", ModelChoice("nope", "nope"), {})


def test_cloud_model_needs_prices():
    with pytest.raises(ValidationError, match="required for a cloud model"):
        ep("c", local=False, price_in_per_mtok=None, price_out_per_mtok=None)


def test_local_model_needs_no_prices():
    e = ep("l", local=True, price_in_per_mtok=None, price_out_per_mtok=None)
    assert e.price_in_per_mtok is None


def test_call_cost():
    cloud = ep("c", price_in_per_mtok=3, price_out_per_mtok=15)
    assert call_cost(cloud, Usage(1_000_000, 200_000)) == pytest.approx(6.0)
    local = ep("l", local=True, price_in_per_mtok=None, price_out_per_mtok=None)
    assert call_cost(local, Usage(5000, 500)) == 0.0
