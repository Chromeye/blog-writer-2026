"""Shared test fakes. Import as `from tests.fakes import ...`."""

from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from blog_agent.graph.context import RunContext, RunParams
from blog_agent.graph.state import ChatTurn
from blog_agent.llm.registry import ModelEntry
from blog_agent.llm.types import LLMResult, Message, Role
from blog_agent.research.types import FetchedPage, SearchHit
from blog_agent.tone import ToneLibrary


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


def chat_turn(
    text: str, *, id: str = "1", topic: str = "AI video", typed: bool = True
) -> ChatTurn:
    """A chat turn; by default one the editor typed under the topic "AI video"."""
    return ChatTurn(
        id=id,
        text=text,
        author=None,
        in_reply_to="plan_approval",
        topic=topic,
        typed=typed,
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
        "price_in_per_mtok": 1.0,
        "price_out_per_mtok": 2.0,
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
        "price_in_per_mtok": 1.0,
        "price_out_per_mtok": 2.0,
    }
    fields.update(kw)
    return ModelEntry(**fields)  # type: ignore[arg-type]


def ok(text: str = "", parsed: BaseModel | None = None) -> LLMResult:
    return LLMResult(text, parsed, "complete")


def empty() -> LLMResult:
    return LLMResult("", None, "complete")


def length() -> LLMResult:
    return LLMResult("", None, "length")


class FakeLLM:
    """Stands in for a finished LLMClient: scripted results per role, no retry logic."""

    def __init__(self, script: dict[Role, list[LLMResult | Exception]]) -> None:
        self._script = {role: list(items) for role, items in script.items()}
        self.calls: list[tuple[Role, bool | None, list[Message]]] = []

    async def call(
        self,
        role: Role,
        messages: list[Message],
        *,
        schema: type[BaseModel] | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        self.calls.append((role, thinking, messages))
        queue = self._script.get(role)
        if not queue:
            raise AssertionError(
                f"FakeLLM has no scripted result left for role {role!r}"
            )
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_ctx(**overrides: object) -> RunContext:
    """A RunContext with default params and inert fakes; override any field via kw."""
    fields: dict[str, object] = {
        "params": RunParams(),
        "llm": FakeLLM({}),
        "search": FakeSearch([]),
        "fetcher": FakeFetcher({}),
        "tone": ToneLibrary(Path("/nonexistent-tone-samples")),
        "today": date(2026, 12, 7),
    }
    fields.update(overrides)
    return RunContext(**fields)  # type: ignore[arg-type]
