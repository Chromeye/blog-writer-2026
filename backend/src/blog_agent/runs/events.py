"""In-process event bus: one fan-out per article, pure asyncio."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal
from uuid import UUID

EventKind = Literal["article", "chat", "progress", "deleted"]
QUEUE_SIZE = 256


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[UUID, set[asyncio.Queue[tuple[str, dict]]]] = defaultdict(set)

    def publish(self, article_id: UUID, kind: EventKind, data: dict) -> None:
        """Never blocks or raises; a full queue drops its oldest event."""
        for queue in list(self._subs.get(article_id, ())):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait((kind, data))
            except asyncio.QueueFull:
                pass

    @asynccontextmanager
    async def subscribe(
        self, article_id: UUID
    ) -> AsyncIterator[asyncio.Queue[tuple[str, dict]]]:
        queue: asyncio.Queue[tuple[str, dict]] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subs[article_id].add(queue)
        try:
            yield queue
        finally:
            subs = self._subs.get(article_id)
            if subs is not None:
                subs.discard(queue)
                if not subs:
                    del self._subs[article_id]

    def subscriber_count(self, article_id: UUID) -> int:
        return len(self._subs.get(article_id, ()))
