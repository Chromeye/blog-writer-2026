"""Live event stream (SSE) for one article: snapshot first, then bus events."""

import asyncio
import json
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from blog_agent.api.articles import ArticleDetail
from blog_agent.api.deps import AppDeps, Deps

router = APIRouter()


def _frame(kind: str, data: object) -> str:
    # Compact JSON never contains a raw newline, so one `data:` line is enough.
    body = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return f"event: {kind}\ndata: {body}\n\n"


async def event_stream(
    deps: AppDeps, article_id: UUID, *, heartbeat_s: float = 15
) -> AsyncIterator[str]:
    # Subscribe before reading the snapshot: a change between the two is queued.
    async with deps.bus.subscribe(article_id) as queue:
        article = await deps.repo.get_article(article_id)
        if article is None:
            yield _frame("deleted", {})
            return
        detail = ArticleDetail(
            article=article, messages=await deps.repo.messages(article_id)
        )
        yield _frame("snapshot", detail.model_dump(mode="json"))
        while True:
            try:
                kind, data = await asyncio.wait_for(queue.get(), heartbeat_s)
            except TimeoutError:
                yield ": ping\n\n"
                continue
            yield _frame(kind, data)
            if kind == "deleted":
                return


@router.get("/articles/{article_id}/events")
async def stream_events(article_id: UUID, deps: Deps) -> StreamingResponse:
    if await deps.repo.get_article(article_id) is None:
        raise HTTPException(status_code=404, detail="No such article")
    return StreamingResponse(
        event_stream(deps, article_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
