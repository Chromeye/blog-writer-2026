"""Tavily search client."""

import asyncio
from typing import Literal

from tavily import AsyncTavilyClient

from blog_agent.research.types import SearchHit


class TavilySearch:
    def __init__(self, api_key: str) -> None:
        self._client = AsyncTavilyClient(api_key=api_key)

    async def search(
        self,
        queries: list[str],
        *,
        max_results: int,
        topic: Literal["general", "news"] = "news",
    ) -> list[SearchHit]:
        responses = await asyncio.gather(
            *(
                self._client.search(
                    query=q,
                    max_results=max_results,
                    include_raw_content="text",
                    topic=topic,
                )
                for q in queries
            )
        )
        return [
            SearchHit(
                title=r["title"],
                url=r["url"],
                content=r["content"],
                score=r["score"],
                published_date=r.get("published_date"),
                raw_content=r.get("raw_content"),
            )
            for resp in responses
            for r in resp["results"]
        ]
