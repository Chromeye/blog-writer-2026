"""Crawl farm client: fetches page HTML through an authenticated relay."""

import asyncio
import logging

import aiohttp

from blog_agent.research.types import FetchedPage, PageFetcher

logger = logging.getLogger(__name__)


class CrawlFarmFetcher(PageFetcher):
    def __init__(
        self,
        relay_url: str,
        key: str,
        *,
        max_concurrency: int = 3,
        timeout_s: float = 90,
    ) -> None:
        self._relay_url = relay_url
        self._key = key
        self._max_concurrency = max_concurrency
        self._timeout = aiohttp.ClientTimeout(total=timeout_s)

    async def fetch(self, urls: list[str]) -> dict[str, FetchedPage]:
        semaphore = asyncio.Semaphore(self._max_concurrency)
        headers = {"Authorization": f"Bearer {self._key}"}
        async with aiohttp.ClientSession(
            headers=headers, timeout=self._timeout
        ) as session:
            pages = await asyncio.gather(
                *(self._fetch_one(session, semaphore, u) for u in urls)
            )
        return {page.requested_url: page for page in pages}

    async def _fetch_one(
        self, session: aiohttp.ClientSession, semaphore: asyncio.Semaphore, url: str
    ) -> FetchedPage:
        failed = FetchedPage(
            requested_url=url, final_url=url, html=None, text=None, doc_type="error"
        )
        try:
            async with (
                semaphore,
                session.post(
                    self._relay_url, json={"url": url, "client": "office-blog-writer"}
                ) as resp,
            ):
                resp.raise_for_status()
                data = await resp.json()
        # Log the page URL and the status or error type only: aiohttp's messages
        # name the relay's address.
        except aiohttp.ClientResponseError as exc:
            logger.warning("Crawl farm fetch failed for %s: status %s", url, exc.status)
            return failed
        except (TimeoutError, aiohttp.ClientError, ValueError) as exc:
            logger.warning(
                "Crawl farm fetch failed for %s: %s", url, type(exc).__name__
            )
            return failed

        if not isinstance(data, dict):
            logger.warning("Crawl farm returned a non-object body for %s", url)
            return failed

        status = data.get("statusCode")
        if not (isinstance(status, int) and (200 <= status < 300 or status == 304)):
            logger.warning("Crawl farm site error for %s: status %s", url, status)
            return failed
        html = data.get("html")
        if not html:
            logger.warning("Crawl farm returned no HTML for %s", url)
            return failed
        return FetchedPage(
            requested_url=url,
            final_url=data.get("finalUrl") or url,
            html=html,
            text=None,
            doc_type="html",
        )
