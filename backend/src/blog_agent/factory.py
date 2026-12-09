"""Build a run's context (models, search, fetcher, tone samples) from settings."""

from datetime import date

from blog_agent.config import EnvSettings
from blog_agent.graph.context import RunContext, RunParams
from blog_agent.llm.invoke import LLMClient
from blog_agent.llm.registry import ModelChoice, ModelEntry, RegistryError, load_models
from blog_agent.research.crawl_farm import CrawlFarmFetcher
from blog_agent.research.tavily import TavilySearch
from blog_agent.tone import ToneLibrary


def build_context(
    settings: EnvSettings,
    params: RunParams,
    choice: ModelChoice,
    models: dict[str, ModelEntry] | None = None,
) -> RunContext:
    """`models` defaults to reading the models file; the API passes its startup copy."""
    if models is None:
        models = load_models(settings.models_file)
    for model_id in (choice.thinking_model, choice.fast_model):
        if model_id not in models:
            raise RegistryError(f"unknown model: {model_id}")
    return RunContext(
        params=params,
        llm=LLMClient(models, choice),
        search=TavilySearch(settings.tavily_api_key.get_secret_value()),
        fetcher=CrawlFarmFetcher(
            settings.crawl_farm_url, settings.crawl_farm_key.get_secret_value()
        ),
        tone=ToneLibrary(settings.tone_samples_dir),
        today=date.today(),
    )
