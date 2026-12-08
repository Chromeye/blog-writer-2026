"""Shared research types."""

from typing import Literal, TypedDict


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
