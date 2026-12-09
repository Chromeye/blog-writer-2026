from uuid import uuid4

import pytest

from blog_agent.runs.events import EventBus


async def test_publish_reaches_only_that_articles_subscribers():
    bus, a, b = EventBus(), uuid4(), uuid4()
    async with bus.subscribe(a) as qa, bus.subscribe(b) as qb:
        bus.publish(a, "progress", {"text": "x"})
        assert qa.get_nowait() == ("progress", {"text": "x"})
        assert qb.empty()


async def test_unsubscribe_on_exit():
    bus, a = EventBus(), uuid4()
    async with bus.subscribe(a):
        assert bus.subscriber_count(a) == 1
    assert bus.subscriber_count(a) == 0
    bus.publish(a, "progress", {})  # no subscribers: no error


async def test_full_queue_drops_oldest():
    bus, a = EventBus(), uuid4()
    async with bus.subscribe(a) as q:
        for i in range(300):
            bus.publish(a, "progress", {"i": i})
        assert q.qsize() == 256
        assert q.get_nowait()[1] == {"i": 44}


async def test_unsubscribe_when_exiting_with_exception():
    bus, a = EventBus(), uuid4()
    with pytest.raises(RuntimeError):
        async with bus.subscribe(a):
            raise RuntimeError("boom")
    assert bus.subscriber_count(a) == 0
