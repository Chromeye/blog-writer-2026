from unittest.mock import AsyncMock, patch

from blog_agent.research.tavily import TavilySearch
from blog_agent.research.types import FetchedPage
from tests.fakes import FakeFetcher, FakeSearch, make_hit


async def test_tavily_search_flattens_in_query_order():
    a = {
        "title": "A",
        "url": "https://a.example/",
        "content": "ca",
        "score": 0.8,
        "published_date": "2026-01-01",
        "raw_content": "raw a",
    }
    b = {"title": "B", "url": "https://b.example/", "content": "cb", "score": 0.6}
    mock = AsyncMock(side_effect=[{"results": [a]}, {"results": [b]}])
    with patch("tavily.AsyncTavilyClient.search", mock):
        hits = await TavilySearch("k").search(["q1", "q2"], max_results=2)
    assert hits == [
        {**a},
        {**b, "published_date": None, "raw_content": None},
    ]
    mock.assert_any_await(
        query="q1", max_results=2, include_raw_content="text", topic="news"
    )
    mock.assert_any_await(
        query="q2", max_results=2, include_raw_content="text", topic="news"
    )


async def test_fake_search_records_calls_and_exhausts_to_empty():
    h = make_hit("https://a.example/")
    fs = FakeSearch([[h]])
    assert await fs.search(["q"], max_results=3, topic="general") == [h]
    assert await fs.search(["q2"], max_results=1) == []
    assert fs.calls == [(["q"], 3, "general"), (["q2"], 1, "news")]
    assert h["title"] == "Title for https://a.example/"


async def test_fake_fetcher_returns_error_page_for_unknown_url():
    ok = FetchedPage(
        "https://a.example/", "https://a.example/", "<p>x</p>", "x", "html"
    )
    ff = FakeFetcher({"https://a.example/": ok})
    out = await ff.fetch(["https://a.example/", "https://b.example/"])
    assert out["https://a.example/"] is ok
    assert out["https://b.example/"].doc_type == "error"
    assert out["https://b.example/"].text is None
    assert ff.calls == [["https://a.example/", "https://b.example/"]]
