import os
import uuid

import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from blog_agent.persistence import open_checkpointer

pytestmark = pytest.mark.pg


async def test_open_checkpointer_sets_up_and_can_be_reopened():
    db = os.environ["TEST_DATABASE_URL"]
    cfg = {"configurable": {"thread_id": uuid.uuid4().hex}}
    async with open_checkpointer(db) as saver:
        assert isinstance(saver, AsyncPostgresSaver)
        # setup() ran: the checkpoint tables exist and can be queried.
        assert await saver.aget_tuple(cfg) is None
    async with open_checkpointer(db) as saver:  # setup() again is harmless
        assert [c async for c in saver.alist(cfg)] == []
