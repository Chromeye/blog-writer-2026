import json
from datetime import date

import pytest

from blog_agent.config import EnvSettings
from blog_agent.factory import build_context
from blog_agent.graph.context import RunParams
from blog_agent.llm.invoke import LLMClient
from blog_agent.llm.registry import ModelChoice, RegistryError
from blog_agent.research.crawl_farm import CrawlFarmFetcher
from blog_agent.research.tavily import TavilySearch
from blog_agent.tone import ToneLibrary


@pytest.fixture
def settings(tmp_path) -> EnvSettings:
    models = tmp_path / "models.json"
    models.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "id": "local",
                        "label": "Local",
                        "provider": "openai_compatible",
                        "base_url": "http://llm.test/v1",
                        "model": "m",
                        "local": True,
                    }
                ]
            }
        )
    )
    return EnvSettings(
        _env_file=None,
        database_url="postgresql://u:p@db.example:5432/blog",
        models_file=models,
        tavily_api_key="t",
        crawl_farm_url="https://relay.example/fetch-html",
        crawl_farm_key="k",
        tone_samples_dir=tmp_path / "tone",
    )


def test_build_context_wires_services(settings):
    params = RunParams(word_target=900)
    ctx = build_context(settings, params, ModelChoice("local", "local"))
    assert ctx.params is params
    assert isinstance(ctx.llm, LLMClient)
    assert isinstance(ctx.search, TavilySearch)
    assert isinstance(ctx.fetcher, CrawlFarmFetcher)
    assert isinstance(ctx.tone, ToneLibrary)
    assert ctx.tone.root == settings.tone_samples_dir
    assert ctx.today == date.today()


@pytest.mark.parametrize(
    "choice", [ModelChoice("nope", "local"), ModelChoice("local", "nope")]
)
def test_build_context_rejects_unknown_model(settings, choice):
    with pytest.raises(RegistryError, match="unknown model: nope"):
        build_context(settings, RunParams(), choice)


def test_build_context_uses_injected_models(settings):
    from tests.fakes import ep

    models = {"other": ep("other")}  # not in the models file
    ctx = build_context(settings, RunParams(), ModelChoice("other", "other"), models)
    assert ctx.llm._models is models
    with pytest.raises(RegistryError, match="unknown model: local"):
        build_context(settings, RunParams(), ModelChoice("local", "other"), models)
