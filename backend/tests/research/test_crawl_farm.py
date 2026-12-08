"""Crawl farm tests against an in-process relay on localhost.

aioresponses 0.7.9 cannot build responses with aiohttp 3.14, so the relay is
a small aiohttp server bound to 127.0.0.1 (no external network).
"""

import logging
from collections.abc import AsyncIterator, Callable

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from blog_agent.research.crawl_farm import CrawlFarmFetcher


class Relay:
    def __init__(self) -> None:
        self.requests: list[tuple[dict[str, str], dict]] = []
        self.replies: list[
            web.StreamResponse | Callable[[dict], web.StreamResponse]
        ] = []
        self.url = ""

    def reply_json(self, payload: dict) -> None:
        self.replies.append(web.json_response(payload))

    def reply_status(self, status: int) -> None:
        self.replies.append(web.Response(status=status))

    async def handle(self, request: web.Request) -> web.StreamResponse:
        body = await request.json()
        self.requests.append((dict(request.headers), body))
        return self.replies.pop(0)


@pytest.fixture
async def relay() -> AsyncIterator[Relay]:
    r = Relay()
    app = web.Application()
    app.router.add_post("/fetch-html", r.handle)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    r.url = str(server.make_url("/fetch-html"))
    try:
        yield r
    finally:
        await server.close()


async def test_fetch_ok(relay):
    relay.reply_json(
        {
            "statusCode": 200,
            "html": "<html><body><p>hi</p></body></html>",
            "finalUrl": "https://a.example/x",
        }
    )
    pages = await CrawlFarmFetcher(relay.url, "k").fetch(["https://a.example/x"])
    page = pages["https://a.example/x"]
    assert page.doc_type == "html"
    assert "hi" in page.html
    assert page.text is None


async def test_fetch_isolates_failures(relay):
    relay.reply_status(502)
    relay.reply_json(
        {"statusCode": 200, "html": "<p>ok</p>", "finalUrl": "https://b.example"}
    )
    pages = await CrawlFarmFetcher(relay.url, "k", max_concurrency=1).fetch(
        ["https://a.example", "https://b.example"]
    )
    assert set(pages) == {"https://a.example", "https://b.example"}
    assert pages["https://a.example"].doc_type == "error"
    assert pages["https://b.example"].doc_type == "html"


async def test_fetch_keys_by_requested_url(relay):
    relay.reply_json(
        {
            "statusCode": 200,
            "html": "<p>ok</p>",
            "finalUrl": "https://a.example/after-redirect",
        }
    )
    pages = await CrawlFarmFetcher(relay.url, "k").fetch(["https://a.example/before"])
    page = pages["https://a.example/before"]
    assert page.requested_url == "https://a.example/before"
    assert page.final_url == "https://a.example/after-redirect"


async def test_site_error_status_is_error(relay):
    relay.reply_json({"statusCode": 403, "html": "", "finalUrl": "https://a.example"})
    pages = await CrawlFarmFetcher(relay.url, "k").fetch(["https://a.example"])
    page = pages["https://a.example"]
    assert page.doc_type == "error"
    assert page.html is None
    assert page.final_url == "https://a.example"


async def test_304_counts_as_success(relay):
    relay.reply_json({"statusCode": 304, "html": "<p>cached</p>"})
    pages = await CrawlFarmFetcher(relay.url, "k").fetch(["https://a.example"])
    page = pages["https://a.example"]
    assert page.doc_type == "html"
    assert page.final_url == "https://a.example"


async def test_empty_html_is_error(relay):
    relay.reply_json({"statusCode": 200, "html": ""})
    pages = await CrawlFarmFetcher(relay.url, "k").fetch(["https://a.example"])
    assert pages["https://a.example"].doc_type == "error"


async def test_sends_bearer_key_and_body(relay):
    relay.reply_json({"statusCode": 200, "html": "<p>ok</p>"})
    await CrawlFarmFetcher(relay.url, "secret-key").fetch(["https://a.example"])
    headers, body = relay.requests[0]
    assert headers["Authorization"] == "Bearer secret-key"
    assert body == {"url": "https://a.example", "client": "office-blog-writer"}


async def test_failure_logged_without_key(relay, caplog):
    relay.reply_status(502)
    with caplog.at_level(logging.WARNING):
        await CrawlFarmFetcher(relay.url, "secret-key").fetch(["https://a.example"])
    assert "https://a.example" in caplog.text
    assert "secret-key" not in caplog.text
    assert "status 502" in caplog.text
    assert relay.url not in caplog.text and "127.0.0.1" not in caplog.text


async def test_connection_failure_logged_without_relay_address(caplog):
    relay_url = "http://127.0.0.1:1/fetch-html"  # nothing listens on port 1
    with caplog.at_level(logging.WARNING):
        pages = await CrawlFarmFetcher(relay_url, "k").fetch(["https://a.example"])
    assert pages["https://a.example"].doc_type == "error"
    assert "https://a.example" in caplog.text
    assert "127.0.0.1" not in caplog.text


async def test_non_object_body_is_isolated(relay):
    relay.replies.append(web.json_response(["not", "an", "object"]))
    relay.reply_json(
        {"statusCode": 200, "html": "<p>ok</p>", "finalUrl": "https://b.example"}
    )
    pages = await CrawlFarmFetcher(relay.url, "k", max_concurrency=1).fetch(
        ["https://a.example", "https://b.example"]
    )
    assert set(pages) == {"https://a.example", "https://b.example"}
    assert pages["https://a.example"].doc_type == "error"
    assert pages["https://b.example"].doc_type == "html"
