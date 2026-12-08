"""Shared research types."""

from dataclasses import dataclass
from typing import Literal, Protocol, TypedDict


class ResearchDoc(TypedDict):
    title: str
    url: str
    content: str
    score: float
    published_date: str | None
    raw: str
    raw_source: Literal["farm", "tavily"]
    # ok: farm text used; error: the fetch failed; walled: farm page was
    # login-walled or too short. For error/walled, raw is Tavily's text.
    farm_status: Literal["ok", "error", "walled"]


@dataclass
class FetchedPage:
    """One page from a fetcher, keyed by the URL that was requested."""

    requested_url: str
    final_url: str
    html: str | None
    text: str | None
    doc_type: Literal["html", "pdf", "error"]


class PageFetcher(Protocol):
    async def fetch(self, urls: list[str]) -> dict[str, FetchedPage]:
        """Fetch every URL; the result has an entry per requested URL."""
        ...
