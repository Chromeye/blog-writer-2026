"""Live smoke test against real services. Run with `uv run pytest -m live`."""

import os
import uuid

import pytest

from blog_agent.config import load_env_file, load_settings
from blog_agent.factory import build_context
from blog_agent.graph.build import build_graph
from blog_agent.graph.context import RunParams
from blog_agent.llm.registry import default_choice, load_models
from blog_agent.persistence import open_checkpointer


@pytest.mark.live
@pytest.mark.pg
async def test_live_smoke():
    load_env_file()
    settings = load_settings()
    choice = default_choice(load_models(settings.models_file))
    ctx = build_context(settings, RunParams(), choice)
    cfg = {"configurable": {"thread_id": f"live-{uuid.uuid4().hex}"}}
    topic = {"user_topic": "latest open-source video codecs", "company": "streameye"}
    async with open_checkpointer(os.environ["TEST_DATABASE_URL"]) as saver:
        out = await build_graph(saver).ainvoke(topic, cfg, context=ctx)
    q = out["__interrupt__"][0].value
    assert q["kind"] == "plan_approval", q["message"]
    assert q["details"]["plan"].strip()
