"""Shared test fakes. Import as `from tests.fakes import ...`."""

from typing import Literal

from blog_agent.llm.registry import ModelEntry
from blog_agent.research.types import FetchedPage, SearchHit


def make_hit(
    url: str,
    score: float = 0.9,
    title: str | None = None,
    raw: str | None = "x" * 900,
) -> SearchHit:
    return SearchHit(
        title=title if title is not None else f"Title for {url}",
        url=url,
        content="short summary",
        score=score,
        published_date=None,
        raw_content=raw,
    )


class FakeSearch:
    def __init__(self, hits_per_call: list[list[SearchHit]]) -> None:
        self._queue = list(hits_per_call)
        self.calls: list[tuple[list[str], int, str]] = []

    async def search(
        self,
        queries: list[str],
        *,
        max_results: int,
        topic: Literal["general", "news"] = "news",
    ) -> list[SearchHit]:
        self.calls.append((queries, max_results, topic))
        return self._queue.pop(0) if self._queue else []


class FakeFetcher:
    def __init__(self, pages: dict[str, FetchedPage]) -> None:
        self._pages = pages
        self.calls: list[list[str]] = []

    async def fetch(self, urls: list[str]) -> dict[str, FetchedPage]:
        self.calls.append(list(urls))
        return {
            u: self._pages.get(
                u,
                FetchedPage(
                    requested_url=u, final_url=u, html=None, text=None, doc_type="error"
                ),
            )
            for u in urls
        }


def ep(id: str, **kw: object) -> ModelEntry:
    """A valid enabled openai_compatible ModelEntry; override fields via kw."""
    fields: dict[str, object] = {
        "id": id,
        "label": id,
        "provider": "openai_compatible",
        "base_url": "http://llm.test/v1",
        "model": "m",
    }
    fields.update(kw)
    return ModelEntry(**fields)  # type: ignore[arg-type]


def ep_claude(**kw: object) -> ModelEntry:
    """A valid enabled anthropic ModelEntry; override fields via kw."""
    fields: dict[str, object] = {
        "id": "claude",
        "label": "Claude",
        "provider": "anthropic",
        "model": "claude-opus-5-5",
        "api_key_env": "ANTHROPIC_API_KEY",
        "thinking_control": "anthropic_effort",
    }
    fields.update(kw)
    return ModelEntry(**fields)  # type: ignore[arg-type]
