"""Pins the LangGraph behaviour the "keep previous version" revert relies on.

The revert runs the compiled graph once with input `None` and a config naming the
checkpoint where the `finished` question was pending. If an upgrade breaks one of
these tests, read docs/upgrading-langgraph.md before touching the revert.
"""

import uuid

import pytest
from langgraph.types import Command

from blog_agent.graph.hitl import NO_REPLY
from blog_agent.llm.types import LLMOutputError
from blog_agent.runs.revert import finished_checkpoint
from blog_agent.runs.stages import has_failed_task, merged_values
from tests.fakes import FakeLLM, FakeSearch, good_hit, make_ctx, ok, script

pytestmark = pytest.mark.pg

INPUT = {"user_topic": "AI video", "company": "streameye"}
PASS = ok("_PASS_")


def make(**roles):
    llm = FakeLLM(script(**roles))
    ctx = make_ctx(llm=llm, search=FakeSearch([[good_hit()]]))
    return llm, ctx


def cfg_for(thread_id) -> dict:
    return {"configurable": {"thread_id": str(thread_id)}}


async def pending(graph, thread_id):
    snap = await graph.aget_state(cfg_for(thread_id), subgraphs=True)
    return snap.interrupts[0].value["kind"], snap


async def start_to_finished(graph, ctx, thread_id):
    cfg = cfg_for(thread_id)
    await graph.ainvoke(INPUT, cfg, context=ctx)
    await graph.ainvoke(Command(resume={"option": "approve"}), cfg, context=ctx)
    assert (await pending(graph, thread_id))[0] == "finished"


async def feedback_pass(graph, ctx, thread_id, text):
    """Send feedback; return the exception the pass raised, or None."""
    try:
        await graph.ainvoke(
            Command(resume={"text": text}), cfg_for(thread_id), context=ctx
        )
    except Exception as exc:  # noqa: BLE001 - the scripted failure
        return exc
    return None


async def review_pass(graph, ctx, thread_id):
    """Press "Review with the agent"; return the exception the pass raised, or None."""
    try:
        await graph.ainvoke(
            Command(resume={"option": "agent_review"}), cfg_for(thread_id), context=ctx
        )
    except Exception as exc:  # noqa: BLE001 - the scripted failure
        return exc
    return None


async def revert(graph, ctx, thread_id):
    cfg = await finished_checkpoint(graph, thread_id)
    assert cfg is not None
    await graph.ainvoke(None, cfg, context=ctx)


async def drop(graph, thread_id):
    await graph.checkpointer.adelete_thread(str(thread_id))


async def failed_scenario(graph, **roles):
    roles.setdefault("writer", [ok("ARTICLE"), RuntimeError("boom"), ok("ARTICLE NEW")])
    roles.setdefault("validator", [PASS, PASS])
    llm, ctx = make(**roles)
    tid = uuid.uuid4()
    await start_to_finished(graph, ctx, tid)
    await feedback_pass(graph, ctx, tid, "OLD FEEDBACK")
    return llm, ctx, tid


async def test_finished_checkpoint_is_none_before_the_article_finishes(graph):
    _, ctx = make()
    tid = uuid.uuid4()
    await graph.ainvoke(INPUT, cfg_for(tid), context=ctx)
    assert (await pending(graph, tid))[0] == "plan_approval"
    assert await finished_checkpoint(graph, tid) is None
    await drop(graph, tid)


async def test_revert_after_a_failed_pass_restores_finished_and_makes_no_model_call(
    graph,
):
    llm, ctx = make(writer=[ok("ARTICLE"), RuntimeError("boom")], validator=[PASS])
    tid = uuid.uuid4()
    await start_to_finished(graph, ctx, tid)
    assert isinstance(await feedback_pass(graph, ctx, tid, "OLD FEEDBACK"), Exception)
    calls = len(llm.calls)

    await revert(graph, ctx, tid)

    assert len(llm.calls) == calls
    kind, snap = await pending(graph, tid)
    assert kind == "finished"
    values = merged_values(snap)
    assert values["final_article"] == "ARTICLE"
    assert not has_failed_task(snap)
    assert not values.get("human_feedback")
    await drop(graph, tid)


async def test_new_feedback_after_revert_uses_only_the_new_feedback(graph):
    llm, ctx, tid = await failed_scenario(graph)
    await revert(graph, ctx, tid)

    await graph.ainvoke(
        Command(resume={"text": "NEW FEEDBACK"}), cfg_for(tid), context=ctx
    )

    last_writer = [c for c in llm.calls if c[0] == "writer"][-1]
    assert "NEW FEEDBACK" in str(last_writer[2])
    assert "OLD FEEDBACK" not in str(last_writer[2])
    kind, snap = await pending(graph, tid)
    assert kind == "finished"
    assert merged_values(snap)["final_article"] == "ARTICLE NEW"
    await drop(graph, tid)


async def test_no_reply_after_a_revert_asks_finished_again_without_a_model_call(
    graph,
):
    llm, ctx, tid = await failed_scenario(graph)
    await revert(graph, ctx, tid)
    calls = len(llm.calls)

    await graph.ainvoke(Command(resume=NO_REPLY), cfg_for(tid), context=ctx)

    assert (await pending(graph, tid))[0] == "finished"
    assert len(llm.calls) == calls
    await drop(graph, tid)


async def test_revert_after_two_finished_passes_lands_on_the_second(graph):
    _, ctx = make(
        writer=[ok("ARTICLE"), ok("ARTICLE 2"), RuntimeError("boom")],
        validator=[PASS, PASS],
    )
    tid = uuid.uuid4()
    await start_to_finished(graph, ctx, tid)
    assert await feedback_pass(graph, ctx, tid, "first") is None
    assert (await pending(graph, tid))[0] == "finished"
    assert isinstance(await feedback_pass(graph, ctx, tid, "second"), Exception)

    await revert(graph, ctx, tid)

    kind, snap = await pending(graph, tid)
    assert kind == "finished"
    assert merged_values(snap)["final_article"] == "ARTICLE 2"
    await drop(graph, tid)


async def test_revert_twice_in_a_row_is_harmless(graph):
    llm, ctx, tid = await failed_scenario(graph)
    await revert(graph, ctx, tid)
    calls = len(llm.calls)

    await revert(graph, ctx, tid)

    kind, snap = await pending(graph, tid)
    assert kind == "finished"
    assert merged_values(snap)["final_article"] == "ARTICLE"
    assert not has_failed_task(snap)
    assert len(llm.calls) == calls
    await drop(graph, tid)


async def test_revert_after_a_pass_stopped_at_the_validator_question(graph):
    _, ctx = make(
        writer=[ok("ARTICLE")],
        validator=[PASS, LLMOutputError("validator")],
    )
    tid = uuid.uuid4()
    await start_to_finished(graph, ctx, tid)
    await review_pass(graph, ctx, tid)
    assert (await pending(graph, tid))[0] == "validator_empty"

    await revert(graph, ctx, tid)

    kind, snap = await pending(graph, tid)
    assert kind == "finished"
    assert merged_values(snap)["final_article"] == "ARTICLE"
    await drop(graph, tid)


async def test_revert_restores_the_kept_validator_feedback(graph):
    """The finished version's feedback comes back, not the abandoned pass's."""
    _, ctx = make(
        writer=[ok("ARTICLE"), ok("ARTICLE 2"), RuntimeError("boom")],
        validator=[ok("- fix A"), PASS, ok("- fix B")],
    )
    tid = uuid.uuid4()
    await start_to_finished(graph, ctx, tid)
    _, snap = await pending(graph, tid)
    values = merged_values(snap)
    assert values["kept_validator_feedback"] == "- fix A"
    assert values["last_validator_feedback"] == ""

    assert isinstance(await review_pass(graph, ctx, tid), Exception)
    snap = await graph.aget_state(cfg_for(tid), subgraphs=True)
    assert merged_values(snap)["kept_validator_feedback"] == "- fix B"

    await revert(graph, ctx, tid)

    kind, snap = await pending(graph, tid)
    assert kind == "finished"
    assert merged_values(snap)["kept_validator_feedback"] == "- fix A"
    await drop(graph, tid)
