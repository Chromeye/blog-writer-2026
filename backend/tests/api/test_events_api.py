import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException

from blog_agent.api.events import event_stream, stream_events

pytestmark = pytest.mark.pg

TIMEOUT = 10


async def nxt(gen):
    return await asyncio.wait_for(anext(gen), TIMEOUT)


async def test_stream_starts_with_snapshot_then_events(deps_with_article):
    deps, aid = deps_with_article
    gen = event_stream(deps, aid, heartbeat_s=0.05)
    first = await nxt(gen)
    assert first.startswith("event: snapshot\ndata: {")
    assert first.endswith("}\n\n")
    assert first.count("\n") == 3  # compact JSON on one line
    deps.bus.publish(aid, "progress", {"text": "Found 3 sources"})
    assert await nxt(gen) == 'event: progress\ndata: {"text":"Found 3 sources"}\n\n'
    assert await nxt(gen) == ": ping\n\n"
    await gen.aclose()
    assert deps.bus.subscriber_count(aid) == 0


async def test_event_published_during_snapshot_read_is_delivered(deps_with_article):
    """Subscribe happens before the snapshot read: an event published in between
    is not lost."""
    deps, aid = deps_with_article
    real = deps.repo.get_article

    async def get_article(article_id):
        deps.bus.publish(article_id, "progress", {"text": "mid"})
        return await real(article_id)

    deps.repo.get_article = get_article
    gen = event_stream(deps, aid, heartbeat_s=5)
    assert (await nxt(gen)).startswith("event: snapshot")
    assert await nxt(gen) == 'event: progress\ndata: {"text":"mid"}\n\n'
    await gen.aclose()


async def test_stream_ends_after_deleted(deps_with_article):
    deps, aid = deps_with_article
    gen = event_stream(deps, aid, heartbeat_s=5)
    await nxt(gen)
    deps.bus.publish(aid, "deleted", {})
    assert await nxt(gen) == "event: deleted\ndata: {}\n\n"
    with pytest.raises(StopAsyncIteration):
        await nxt(gen)
    assert deps.bus.subscriber_count(aid) == 0


async def test_unicode_and_newlines_stay_on_one_line(deps_with_article):
    deps, aid = deps_with_article
    gen = event_stream(deps, aid, heartbeat_s=5)
    await nxt(gen)
    deps.bus.publish(aid, "chat", {"text": "line1\nline2 é"})
    frame = await nxt(gen)
    assert frame == 'event: chat\ndata: {"text":"line1\\nline2 é"}\n\n'
    await gen.aclose()


async def test_cancelled_consumer_unsubscribes(deps_with_article):
    deps, aid = deps_with_article
    gen = event_stream(deps, aid, heartbeat_s=60)
    await nxt(gen)
    task = asyncio.ensure_future(anext(gen))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await gen.aclose()
    assert deps.bus.subscriber_count(aid) == 0


async def test_events_endpoint_404(make_client):
    async with make_client() as (c, _deps):
        assert (await c.get(f"/api/articles/{uuid4()}/events")).status_code == 404


async def test_route_headers(deps_with_article):
    deps, aid = deps_with_article
    resp = await stream_events(aid, deps)
    assert resp.media_type == "text/event-stream"
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-accel-buffering"] == "no"
    await resp.body_iterator.aclose()


async def test_route_unknown_article_raises_404(deps_with_article):
    deps, _ = deps_with_article
    with pytest.raises(HTTPException) as exc:
        await stream_events(uuid4(), deps)
    assert exc.value.status_code == 404


async def test_endpoint_through_asgi_when_deleted(deps_with_article):
    """The route is mounted: a stream that ends at once is readable via ASGI."""
    from contextlib import asynccontextmanager

    import httpx

    from blog_agent.api.app import create_app

    deps, aid = deps_with_article

    @asynccontextmanager
    async def open_deps():
        yield deps

    app = create_app(open_deps)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c,
    ):
        task = asyncio.ensure_future(c.get(f"/api/articles/{aid}/events"))
        for _ in range(200):
            if deps.bus.subscriber_count(aid):
                break
            await asyncio.sleep(0.02)
        deps.bus.publish(aid, "deleted", {})
        r = await asyncio.wait_for(task, TIMEOUT)
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache"
    assert r.text.startswith("event: snapshot")
    assert r.text.endswith("event: deleted\ndata: {}\n\n")
