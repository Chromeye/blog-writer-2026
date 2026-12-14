import asyncio
from datetime import UTC, datetime
from typing import TypedDict
from uuid import uuid4

import pytest
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from blog_agent.db.models import Article
from blog_agent.db.repo import Repo
from blog_agent.graph.hitl import NO_REPLY
from blog_agent.graph.prompts import RoutedReply
from blog_agent.llm.registry import ModelChoice
from blog_agent.llm.types import LLMOutputError
from blog_agent.runs.events import EventBus
from blog_agent.runs.manager import (
    INTERRUPTED,
    NO_RESULT,
    BadReply,
    Conflict,
    RunManager,
    _Run,
    stage_after_reply,
)
from tests.fakes import (
    BlockingSearch,
    FakeLLM,
    FakeSearch,
    FlakySearch,
    UsageLLM,
    ep,
    gen,
    good_hit,
    make_ctx,
    ok,
    plan,
    script,
    sel,
)

pytestmark = pytest.mark.pg

TIMEOUT = 10  # seconds; a hang shows up as a failure


async def new_article(repo, topic="AI video"):
    return await repo.create_article(
        topic, "streameye", "Nick", ModelChoice("think-a", "fast-a")
    )


async def finish(m, article_id):
    await asyncio.wait_for(m.wait(article_id), TIMEOUT)


async def entered(search):
    await asyncio.wait_for(search.entered.wait(), TIMEOUT)


def drain(q):
    return [q.get_nowait() for _ in range(q.qsize())]


def two_runs() -> dict:
    """Enough script for two runs to reach plan approval on one shared FakeLLM."""
    return script(
        query_gen=[gen("q")] * 6,
        query_select=[sel("s")] * 2,
        analyser=[plan(), plan()],
    )


def thread(article_id):
    return {"configurable": {"thread_id": str(article_id)}}


async def until_status(q, status):
    """Wait for an `article` event with this status on a bus subscription."""

    async def watch():
        while True:
            kind, data = await q.get()
            if kind == "article" and data["status"] == status:
                return

    await asyncio.wait_for(watch(), TIMEOUT)


async def until(condition):
    async def poll():
        while not condition():
            await asyncio.sleep(0.005)

    await asyncio.wait_for(poll(), TIMEOUT)


def hold(repo, method, when):
    """Make `repo.<method>` wait on the returned gate when `when(args, kw)` holds.

    Returns (gate, reached): `reached` is set once a held call is waiting.
    """
    gate, reached = asyncio.Event(), asyncio.Event()
    original = getattr(repo, method)

    async def held(*args, **kw):
        if when(args, kw):
            reached.set()
            await gate.wait()
        return await original(*args, **kw)

    setattr(repo, method, held)
    return gate, reached


async def at_plan_approval(m, repo):
    a = await new_article(repo)
    await m.start(a.id)
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "needs_input"
    return a


APPROVE = {"option": "approve", "author": "Nick"}


async def approve(m, article_id):
    """Approve the plan; returns the row as `reply` left it (the run is scheduled)."""
    return await asyncio.wait_for(m.reply(article_id, dict(APPROVE)), TIMEOUT)


async def completed_article(m, repo):
    a = await at_plan_approval(m, repo)
    await approve(m, a.id)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert a.status == "completed"
    return a


async def at_no_queries(m, repo):
    """An article waiting at the `no_queries` question (offers Cancel)."""
    a = await new_article(repo)
    await m.start(a.id)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert (a.status, a.pending_interrupt["kind"]) == ("needs_input", "no_queries")
    return a


def no_queries_script(**extra: list) -> dict:
    return script(query_gen=[gen()] * 3, **extra)


async def test_start_runs_to_plan_approval(make_manager):
    m, repo, bus = make_manager(script())
    a = await new_article(repo)
    async with bus.subscribe(a.id) as q:
        await m.start(a.id)
        await finish(m, a.id)
        kinds = [k for k, _ in drain(q)]
    a = await repo.get_article(a.id)
    assert (a.status, a.stage) == ("needs_input", 2)
    assert a.pending_interrupt["kind"] == "plan_approval"
    assert a.plan_md == "PLAN" and a.sources[0]["url"] == "https://a.example/1"
    assert a.progress_note == ""
    msgs = await repo.messages(a.id)
    assert msgs[-1].role == "agent" and msgs[-1].options[0]["id"] == "approve"
    assert msgs[-1].text == a.pending_interrupt["message"]
    assert "progress" in kinds and kinds[-1] == "chat"
    assert not m.is_running(a.id)


async def test_start_refuses_a_running_article(make_manager):
    search = BlockingSearch([[good_hit()]])
    m, repo, _ = make_manager(script(), search=search)
    a = await new_article(repo)
    await m.start(a.id)
    await entered(search)
    with pytest.raises(Conflict):
        await m.start(a.id)
    search.release.set()
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "needs_input"


async def test_statuses_seen_while_running(make_manager):
    m, repo, bus = make_manager(script())
    a = await new_article(repo)
    async with bus.subscribe(a.id) as q:
        await m.start(a.id)
        await finish(m, a.id)
        events = drain(q)
    statuses = [data["status"] for kind, data in events if kind == "article"]
    assert statuses[0] in ("queued", "researching")
    assert "researching" in statuses
    assert statuses.index("researching") < statuses.index("needs_input")
    assert statuses[-1] == "needs_input"


async def test_invariant_failure_marks_failed(make_manager):
    m, repo, _ = make_manager(script(query_select=[ValueError("boom")]))
    a = await new_article(repo)
    await m.start(a.id)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert (a.status, a.failed_stage, a.error) == ("failed", 1, "boom")
    assert a.pending_interrupt is None
    last = (await repo.messages(a.id))[-1]
    assert (last.role, last.text) == ("system", "Failed at Researching topic: boom")
    assert not m.is_running(a.id)


async def test_failure_clears_the_stale_progress_note(make_manager):
    m, repo, _ = make_manager(script(query_select=[ValueError("boom")]))
    a = await new_article(repo)
    await repo.update_article(a.id, progress_note="Found 3 sources")
    await m.start(a.id)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert (a.status, a.progress_note) == ("failed", "")


async def test_unexpected_error_text_stays_out_of_the_row_and_chat(make_manager):
    class OperationalError(Exception):
        pass

    secret = "db.secret.example"
    m, repo, _ = make_manager(
        script(query_select=[OperationalError(f"connection to {secret}:5432 failed")])
    )
    a = await new_article(repo)
    await m.start(a.id)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert a.status == "failed"
    assert a.error == "Unexpected error (OperationalError). See the server log."
    texts = [x.text for x in await repo.messages(a.id)]
    assert not any(secret in t for t in texts + [a.error])
    assert texts[-1].endswith(a.error)


async def test_cancel_while_waiting_for_input(make_manager):
    m, repo, bus = make_manager(script())
    a = await new_article(repo)
    await m.start(a.id)
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "needs_input"
    async with bus.subscribe(a.id) as q:
        out = await asyncio.wait_for(m.cancel(a.id), TIMEOUT)
        events = drain(q)
    assert (out.status, out.pending_interrupt) == ("cancelled", None)
    a = await repo.get_article(a.id)
    assert (a.status, a.pending_interrupt) == ("cancelled", None)
    last = (await repo.messages(a.id))[-1]
    assert (last.role, last.text) == ("system", "Cancelled.")
    assert [k for k, _ in events] == ["article", "chat"]
    with pytest.raises(Conflict):  # already cancelled
        await m.cancel(a.id)


async def test_cancel_failed_article(make_manager):
    m, repo, _ = make_manager(script(query_select=[ValueError("boom")]))
    a = await new_article(repo)
    await m.start(a.id)
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).failed_stage == 1
    out = await m.cancel(a.id)
    assert (out.status, out.error, out.failed_stage) == ("cancelled", None, None)
    a = await repo.get_article(a.id)
    assert (a.error, a.failed_stage) == (None, None)
    assert (await repo.messages(a.id))[-1].text == "Cancelled."


async def test_cancel_while_running(make_manager):
    search = BlockingSearch([[good_hit()]])
    m, repo, _ = make_manager(script(), search=search)
    a = await new_article(repo)
    await m.start(a.id)
    await entered(search)
    assert (await repo.get_article(a.id)).status == "researching"
    task = m._tasks[a.id]
    out = await asyncio.wait_for(m.cancel(a.id), TIMEOUT)
    assert task.cancelled()  # the bookkeeping re-raised CancelledError
    assert (out.status, out.pending_interrupt) == ("cancelled", None)
    assert not m.is_running(a.id)
    a = await repo.get_article(a.id)
    assert a.status == "cancelled"
    msgs = await repo.messages(a.id)
    assert msgs[-1].text == "Cancelled."
    assert sum(msg.text == "Cancelled." for msg in msgs) == 1


async def test_cancel_while_queued(make_manager):
    search = BlockingSearch([[good_hit()], [good_hit()]])
    m, repo, bus = make_manager(two_runs(), search=search, max_concurrent=1)
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    async with bus.subscribe(second.id) as q:
        await m.start(second.id)
        await until_status(q, "queued")
    assert (await repo.get_article(second.id)).status == "queued"
    out = await asyncio.wait_for(m.cancel(second.id), TIMEOUT)
    assert out.status == "cancelled"
    assert not m.is_running(second.id)
    assert (await repo.messages(second.id))[-1].text == "Cancelled."
    # The first run is untouched.
    search.release.set()
    await finish(m, first.id)
    assert (await repo.get_article(first.id)).status == "needs_input"
    assert search.entries == 1


async def test_cancelled_run_frees_its_slot(make_manager):
    search = BlockingSearch([[good_hit()]])
    m, repo, bus = make_manager(two_runs(), search=search, max_concurrent=1)
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    async with bus.subscribe(second.id) as q:
        await m.start(second.id)
        await until_status(q, "queued")
    assert (await repo.get_article(second.id)).status == "queued"
    await asyncio.wait_for(m.cancel(first.id), TIMEOUT)
    search.release.set()
    await finish(m, second.id)
    second = await repo.get_article(second.id)
    assert (second.status, second.pending_interrupt["kind"]) == (
        "needs_input",
        "plan_approval",
    )


async def test_cancel_refused_once_completed(make_manager):
    m, repo, _ = make_manager(script())
    a = await new_article(repo)
    await repo.update_article(a.id, status="completed", completed_at=datetime.now(UTC))
    with pytest.raises(Conflict):
        await m.cancel(a.id)
    # Also while an edit pass is under way: the article has completed once.
    await repo.update_article(a.id, status="editing")
    with pytest.raises(Conflict):
        await m.cancel(a.id)
    assert (await repo.get_article(a.id)).status == "editing"
    assert await repo.messages(a.id) == []


async def test_concurrency_limit_queues(make_manager):
    search = BlockingSearch([[good_hit()], [good_hit()]])
    m, repo, bus = make_manager(two_runs(), search=search, max_concurrent=1)
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    async with bus.subscribe(second.id) as q:
        await m.start(second.id)
        await until_status(q, "queued")
    assert m.is_running(second.id)
    assert (await repo.get_article(second.id)).status == "queued"
    assert search.entries == 1  # the second run has not started its research
    search.release.set()
    await finish(m, first.id)
    await finish(m, second.id)
    assert search.entries == 2
    for a in (first, second):
        a = await repo.get_article(a.id)
        assert (a.status, a.pending_interrupt["kind"]) == (
            "needs_input",
            "plan_approval",
        )


async def test_usage_recorded_per_call(make_manager):
    llm = UsageLLM(script())
    m, repo, bus = make_manager(llm=llm)
    a = await new_article(repo)
    async with bus.subscribe(a.id) as q:
        await m.start(a.id)
        await finish(m, a.id)
        events = drain(q)
    a = await repo.get_article(a.id)
    assert a.status == "needs_input"
    n = len(llm.calls)
    assert n == 5  # 3 query_gen, 1 query_select, 1 analyser
    assert (a.input_tokens, a.output_tokens) == (100 * n, 10 * n)
    assert a.cost_usd == pytest.approx(n * (100 * 1.0 + 10 * 2.0) / 1e6)
    # The refreshed row is published after each recorded call.
    costs = [d["cost_usd"] for k, d in events if k == "article"]
    assert costs[-1] == pytest.approx(a.cost_usd)
    assert sorted(costs) == costs
    texts = [msg.text for msg in await repo.messages(a.id)]
    texts += [d["text"] for k, d in events if k == "progress"]
    texts += [d["progress_note"] for k, d in events if k == "article"]
    assert all("llm_usage" not in t for t in texts)


async def test_usage_of_an_unlisted_model_costs_nothing(make_manager):
    # "think-a" (what UsageLLM reports) is not listed; the run still uses fast-a and
    # a thinking model that is listed.
    models = {
        "think-b": ep("think-b", use_for=["thinking"]),
        "fast-a": ep("fast-a", use_for=["fast"]),
    }
    llm = UsageLLM(script())
    m, repo, _ = make_manager(llm=llm, models=models)
    a = await repo.create_article(
        "AI video", "streameye", "Nick", ModelChoice("think-b", "fast-a")
    )
    await m.start(a.id)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert a.status == "needs_input"
    assert a.input_tokens == 100 * len(llm.calls)
    assert a.cost_usd == 0.0


async def test_delete_waiting_article_removes_thread(make_manager, graph):
    m, repo, bus = make_manager(script())
    a = await new_article(repo)
    await m.start(a.id)
    await finish(m, a.id)
    assert (await graph.aget_state(thread(a.id))).values
    async with bus.subscribe(a.id) as q:
        await asyncio.wait_for(m.delete(a.id), TIMEOUT)
        events = drain(q)
    assert await repo.get_article(a.id) is None
    assert await repo.messages(a.id) == []
    assert not (await graph.aget_state(thread(a.id))).values
    assert events[-1] == ("deleted", {})
    with pytest.raises(KeyError):
        await m.delete(a.id)


async def test_delete_running_article(make_manager, graph):
    search = BlockingSearch([[good_hit()]])
    m, repo, bus = make_manager(script(), search=search)
    a = await new_article(repo)
    await m.start(a.id)
    await entered(search)
    task = m._tasks[a.id]
    async with bus.subscribe(a.id) as q:
        await asyncio.wait_for(m.delete(a.id), TIMEOUT)
        assert task.cancelled()
        search.release.set()
        await asyncio.sleep(0.2)  # time for any stray write to land
        events = drain(q)
    assert not m.is_running(a.id)
    assert await repo.get_article(a.id) is None
    assert await repo.messages(a.id) == []
    assert not (await graph.aget_state(thread(a.id))).values
    # No "cancelled"/"failed" write (or anything else) after the delete.
    assert events == [("deleted", {})]


async def test_delete_queued_article(make_manager):
    search = BlockingSearch([[good_hit()]])
    m, repo, bus = make_manager(two_runs(), search=search, max_concurrent=1)
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    async with bus.subscribe(second.id) as q:
        await m.start(second.id)
        await until_status(q, "queued")  # really waiting for a slot
        task = m._tasks[second.id]
        await asyncio.wait_for(m.delete(second.id), TIMEOUT)
        events = drain(q)
    assert task.cancelled()
    assert [k for k, _ in events] == ["deleted"]
    assert not m.is_running(second.id)
    assert await repo.get_article(second.id) is None
    search.release.set()
    await finish(m, first.id)
    assert (await repo.get_article(first.id)).status == "needs_input"


async def test_shutdown_fails_running_and_queued_runs(make_manager):
    search = BlockingSearch([[good_hit()], [good_hit()]])
    m, repo, bus = make_manager(two_runs(), search=search, max_concurrent=1)
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    async with bus.subscribe(second.id) as q:
        await m.start(second.id)
        await until_status(q, "queued")
    tasks = [m._tasks[first.id], m._tasks[second.id]]
    await asyncio.wait_for(m.shutdown(), TIMEOUT)
    assert all(t.cancelled() for t in tasks)
    for a in (first, second):
        assert not m.is_running(a.id)
        a = await repo.get_article(a.id)
        assert (a.status, a.error) == ("failed", "Interrupted by a server restart")
        assert (a.failed_stage, a.pending_interrupt) == (1, None)
        last = (await repo.messages(a.id))[-1]
        assert (last.role, last.text) == (
            "system",
            "Failed at Researching topic: Interrupted by a server restart",
        )


async def test_unknown_model_fails_cleanly(make_manager):
    m, repo, _ = make_manager(script(), models={"think-a": ep("think-a")})
    a = await new_article(repo)
    await m.start(a.id)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert a.status == "failed" and "fast-a" in a.error
    assert a.failed_stage == 1
    assert (await repo.messages(a.id))[-1].text.startswith(
        "Failed at Researching topic: "
    )


# --- a cancel, shutdown or delete that lands while the run settles -----------------


async def test_cancel_while_settling_into_completed_is_refused(make_manager):
    m, repo, _ = make_manager(script())
    a = await at_plan_approval(m, repo)
    # Hold the write that settles the run as completed.
    gate, reached = hold(
        repo, "update_article", lambda args, kw: kw.get("status") == "completed"
    )
    await approve(m, a.id)
    run_task = m._tasks[a.id]
    await asyncio.wait_for(reached.wait(), TIMEOUT)
    # The row still reads "validating", completed_at unset: cancel's check passes.
    assert (await repo.get_article(a.id)).completed_at is None
    cancelling = asyncio.create_task(m.cancel(a.id))
    await until(lambda: run_task.cancelling() > 0)
    gate.set()
    with pytest.raises(Conflict):
        await asyncio.wait_for(cancelling, TIMEOUT)
    assert run_task.cancelled()
    a = await repo.get_article(a.id)
    assert (a.status, a.stage, a.article_md) == ("completed", 6, "ARTICLE")
    assert a.completed_at is not None and a.pending_interrupt["kind"] == "finished"
    msgs = await repo.messages(a.id)
    assert msgs[-1].role == "agent" and msgs[-1].text == a.pending_interrupt["message"]
    assert all(msg.text != "Cancelled." for msg in msgs)


async def test_shutdown_while_settling_keeps_the_completed_article(make_manager):
    m, repo, _ = make_manager(script())
    a = await at_plan_approval(m, repo)
    # Hold the agent message: the row is already written as completed.
    gate, reached = hold(repo, "add_message", lambda args, kw: args[1] == "agent")
    await approve(m, a.id)
    run_task = m._tasks[a.id]
    await asyncio.wait_for(reached.wait(), TIMEOUT)
    stopping = asyncio.create_task(m.shutdown())
    await until(lambda: run_task.cancelling() > 0)
    gate.set()
    await asyncio.wait_for(stopping, TIMEOUT)
    assert run_task.cancelled()
    a = await repo.get_article(a.id)
    assert (a.status, a.error, a.failed_stage) == ("completed", None, None)
    assert a.completed_at is not None and a.pending_interrupt["kind"] == "finished"
    last = (await repo.messages(a.id))[-1]
    assert (last.role, last.text) == ("agent", a.pending_interrupt["message"])


async def test_cancel_while_settling_into_needs_input_cancels(make_manager):
    m, repo, _ = make_manager(script())
    a = await new_article(repo)
    gate, reached = hold(
        repo, "update_article", lambda args, kw: kw.get("status") == "needs_input"
    )
    await m.start(a.id)
    run_task = m._tasks[a.id]
    await asyncio.wait_for(reached.wait(), TIMEOUT)
    cancelling = asyncio.create_task(m.cancel(a.id))
    await until(lambda: run_task.cancelling() > 0)
    gate.set()
    out = await asyncio.wait_for(cancelling, TIMEOUT)
    # The run settled whole (question asked), then the cancel applied to it.
    assert (out.status, out.pending_interrupt) == ("cancelled", None)
    msgs = await repo.messages(a.id)
    assert [x.role for x in msgs[-2:]] == ["agent", "system"]
    assert msgs[-2].options[0]["id"] == "approve"  # the plan question was asked
    assert msgs[-1].text == "Cancelled."
    assert not m.is_running(a.id)


async def test_delete_while_settling_leaves_nothing(make_manager, graph):
    m, repo, bus = make_manager(script())
    a = await new_article(repo)
    gate, reached = hold(repo, "add_message", lambda args, kw: args[1] == "agent")
    await m.start(a.id)
    await asyncio.wait_for(reached.wait(), TIMEOUT)
    run_task = m._tasks[a.id]
    async with bus.subscribe(a.id) as q:
        deleting = asyncio.create_task(m.delete(a.id))
        await until(lambda: run_task.cancelling() > 0)
        gate.set()
        await asyncio.wait_for(deleting, TIMEOUT)
        events = drain(q)
    assert run_task.cancelled()
    assert await repo.get_article(a.id) is None
    assert await repo.messages(a.id) == []
    assert not (await graph.aget_state(thread(a.id))).values
    # The settle's chat message landed before the delete; nothing came after it.
    assert events[-1] == ("deleted", {})
    assert [k for k, _ in events] == ["chat", "deleted"]


# --- the end of a run: finished, no result, Cancel picked at a gate -----------------


async def test_approve_then_finished(make_manager):
    m, repo, _ = make_manager(script())
    a = await at_plan_approval(m, repo)
    out = await approve(m, a.id)
    # write_check can take minutes: the row says "writing" before any node finishes
    assert (out.status, out.stage, out.pending_interrupt) == ("writing", 3, None)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert (a.status, a.stage, a.article_md) == ("completed", 6, "ARTICLE")
    assert a.completed_at is not None and a.pending_interrupt["kind"] == "finished"
    assert (a.edit_round, a.error, a.failed_stage) == (0, None, None)
    msgs = await repo.messages(a.id)
    user = [x for x in msgs if x.role == "user"]
    assert len(user) == 1
    assert (user[0].text, user[0].author, user[0].chosen_option) == (
        "Approve plan",
        "Nick",
        "approve",
    )
    assert msgs[-1].role == "agent" and msgs[-1].text == a.pending_interrupt["message"]
    assert not m.is_running(a.id)


async def test_run_without_a_result_fails(pool, graph):
    """A graph that ends with no question pending: "The run ended without a result"."""

    class S(TypedDict, total=False):
        user_topic: str
        company: str

    builder = StateGraph(S)
    builder.add_node("noop", lambda state: {"company": state.get("company", "")})
    builder.add_edge(START, "noop")
    builder.add_edge("noop", END)
    tiny = builder.compile(checkpointer=graph.checkpointer)
    repo = Repo(pool)
    models = {"think-a": ep("think-a"), "fast-a": ep("fast-a")}
    m = RunManager(
        tiny, repo, EventBus(), lambda params, _: make_ctx(params=params), models, 2
    )
    a = await new_article(repo)
    try:
        await m.start(a.id)
        await finish(m, a.id)
    finally:
        await m.shutdown()
    a = await repo.get_article(a.id)
    assert (a.status, a.error) == ("failed", NO_RESULT)
    assert (a.failed_stage, a.pending_interrupt) == (1, None)
    last = (await repo.messages(a.id))[-1]
    assert (last.role, last.text) == (
        "system",
        "Failed at Researching topic: The run ended without a result",
    )


async def test_cancel_option_at_a_gate_cancels(make_manager):
    m, repo, _ = make_manager(no_queries_script())
    a = await at_no_queries(m, repo)
    out = await asyncio.wait_for(
        m.reply(a.id, {"option": "cancel", "author": "Nick"}), TIMEOUT
    )
    assert (out.status, out.pending_interrupt) == ("researching", None)
    task = m._tasks[a.id]
    await finish(m, a.id)
    assert not task.cancelled()  # the gate raised RunCancelled; the task ended normally
    a = await repo.get_article(a.id)
    assert (a.status, a.pending_interrupt, a.error) == ("cancelled", None, None)
    msgs = await repo.messages(a.id)
    assert (msgs[-2].role, msgs[-2].text, msgs[-2].chosen_option) == (
        "user",
        "Cancel",
        "cancel",
    )
    assert (msgs[-1].role, msgs[-1].text) == ("system", "Cancelled.")
    assert sum(x.text == "Cancelled." for x in msgs) == 1
    assert not m.is_running(a.id)
    with pytest.raises(Conflict):
        await m.cancel(a.id)


# --- reply -----------------------------------------------------------------------


async def test_feedback_on_completed_article_is_an_edit_pass(make_manager):
    m, repo, bus = make_manager(
        script(
            writer=[ok("ARTICLE"), ok("ARTICLE 2")],
            validator=[ok("_PASS_"), ok("_PASS_")],
        )
    )
    a = await completed_article(m, repo)
    first_completed = a.completed_at
    async with bus.subscribe(a.id) as q:
        out = await asyncio.wait_for(
            m.reply(a.id, {"text": "shorter intro", "author": "Ana"}), TIMEOUT
        )
        assert (out.status, out.edit_round, out.stage) == ("editing", 1, 4)
        assert out.pending_interrupt is None
        await finish(m, a.id)
        events = drain(q)
    a = await repo.get_article(a.id)
    assert (a.status, a.stage, a.article_md, a.edit_round) == (
        "completed",
        6,
        "ARTICLE 2",
        1,
    )
    assert a.pending_interrupt["kind"] == "finished"
    assert a.completed_at is not None and a.completed_at >= first_completed
    statuses = [d["status"] for k, d in events if k == "article"]
    assert statuses[0] == "editing" and statuses[-1] == "completed"
    # An edit pass reads "editing" throughout, never "writing" or "validating".
    assert set(statuses) == {"editing", "completed"}
    user = [x for x in await repo.messages(a.id) if x.role == "user"]
    assert (user[-1].text, user[-1].author, user[-1].chosen_option) == (
        "shorter intro",
        "Ana",
        None,
    )


async def test_two_replies_at_once_resume_once(make_manager):
    llm = FakeLLM(script())
    m, repo, _ = make_manager(llm=llm)
    a = await at_plan_approval(m, repo)
    results = await asyncio.wait_for(
        asyncio.gather(
            m.reply(a.id, dict(APPROVE)),
            m.reply(a.id, dict(APPROVE)),
            return_exceptions=True,
        ),
        TIMEOUT,
    )
    assert sum(isinstance(r, Conflict) for r in results) == 1
    assert sum(isinstance(r, Article) for r in results) == 1
    await finish(m, a.id)
    msgs = await repo.messages(a.id)
    assert [x.role for x in msgs].count("user") == 1
    assert (await repo.get_article(a.id)).status == "completed"
    assert [c[0] for c in llm.calls].count("writer") == 1  # the graph resumed once


async def test_reply_conflicts_when_nothing_pending(make_manager):
    search = BlockingSearch([[good_hit()]])
    m, repo, _ = make_manager(script(), search=search)
    a = await new_article(repo)
    await m.start(a.id)
    await entered(search)
    # Running: the row reads researching.
    with pytest.raises(Conflict):
        await m.reply(a.id, dict(APPROVE))
    # A task runs even though the row reads as waiting with a question.
    question = {
        "kind": "plan_approval",
        "stage": 2,
        "message": "?",
        "options": [{"id": "approve", "label": "Approve plan"}],
        "details": {},
    }
    await repo.update_article(a.id, status="needs_input", pending_interrupt=question)
    with pytest.raises(Conflict):
        await m.reply(a.id, dict(APPROVE))
    assert [x.role for x in await repo.messages(a.id)].count("user") == 0
    search.release.set()
    await finish(m, a.id)

    # Failed (no question pending).
    f = await new_article(repo, "Robots")
    await repo.update_article(f.id, status="failed", failed_stage=1, error="boom")
    with pytest.raises(Conflict):
        await m.reply(f.id, {"text": "go on"})
    # Cancelled.
    c = await new_article(repo, "Drones")
    await repo.update_article(c.id, status="cancelled")
    with pytest.raises(Conflict):
        await m.reply(c.id, dict(APPROVE))
    for x in (f, c):
        assert await repo.messages(x.id) == []
        assert not m.is_running(x.id)
    with pytest.raises(KeyError):
        await m.reply(uuid4(), dict(APPROVE))
    # The checks released the reservation: a real reply still goes through.
    await approve(m, a.id)
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "completed"


async def expect_bad(m, repo, article_id, replies):
    """Each reply raises BadReply and changes nothing: no row write, no chat, no run."""
    before = await repo.get_article(article_id)
    msgs = await repo.messages(article_id)
    for r in replies:
        with pytest.raises(BadReply):
            await asyncio.wait_for(m.reply(article_id, r), TIMEOUT)
        assert not m.is_running(article_id)
    after = await repo.get_article(article_id)
    assert after.pending_interrupt == before.pending_interrupt
    assert (after.status, after.stage, after.edit_round) == (
        before.status,
        before.stage,
        before.edit_round,
    )
    assert after.updated_at == before.updated_at  # nothing written
    assert await repo.messages(article_id) == msgs


async def test_reply_validation(make_manager):
    m, repo, _ = make_manager(
        script(writer=[ok("ARTICLE"), ok("ARTICLE 2")], validator=[ok("_PASS_")] * 2)
    )
    a = await at_plan_approval(m, repo)
    await expect_bad(
        m,
        repo,
        a.id,
        [
            {"option": "nope"},
            {},
            {"option": None, "text": None},
            {"text": "   "},
            {"text": "x" * 10_001},
            {"option": "approve", "text": "x" * 10_001},
            {"option": "cancel"},  # not offered here; the cancel endpoint cancels
        ],
    )
    # The rejected replies released the reservation: a good one goes through.
    await approve(m, a.id)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert a.status == "completed"

    # At finished: no options at all, so any option is refused.
    await expect_bad(
        m, repo, a.id, [{"option": "cancel"}, {"option": "approve"}, {"text": ""}]
    )
    # 10 000 characters is the limit, not over it.
    out = await m.reply(a.id, {"text": "x" * 10_000})
    assert out.status == "editing"
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "completed"

    # An option that needs text, sent without it.
    m2, repo2, _ = make_manager(no_queries_script())
    b = await at_no_queries(m2, repo2)
    await expect_bad(
        m2,
        repo2,
        b.id,
        [{"option": "change_topic"}, {"option": "change_topic", "text": "  "}],
    )


async def test_reply_with_removed_model_fails_cleanly(make_manager):
    m, repo, _ = make_manager(script())
    a = await at_plan_approval(m, repo)
    # A restart with "think-a" gone from models.json (same database and graph).
    m2, _, _ = make_manager(script(), models={"fast-a": ep("fast-a")})
    await asyncio.wait_for(m2.reply(a.id, dict(APPROVE)), TIMEOUT)
    await finish(m2, a.id)
    a = await repo.get_article(a.id)
    assert a.status == "failed" and "think-a" in a.error
    # approving moved the row to stage 3 before the run failed
    assert (a.failed_stage, a.pending_interrupt) == (3, None)
    last = (await repo.messages(a.id))[-1]
    assert last.role == "system" and last.text.startswith(
        "Failed at Writing the article: "
    )
    assert "think-a" in last.text
    assert not m2.is_running(a.id)
    # Retry fails the same way: no stuck run.
    await m2.retry(a.id)
    await finish(m2, a.id)
    a = await repo.get_article(a.id)
    assert a.status == "failed" and "think-a" in a.error
    assert not m2.is_running(a.id)


# --- retry and restart recovery ----------------------------------------------------


async def test_retry_from_checkpoint_does_not_repeat_work(make_manager):
    llm = FakeLLM(script())
    m, repo, _ = make_manager(llm=llm, search=FlakySearch([[good_hit()]]))
    a = await new_article(repo)
    await m.start(a.id)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert (a.status, a.error, a.failed_stage) == ("failed", "boom", 1)
    out = await asyncio.wait_for(m.retry(a.id), TIMEOUT)
    assert (out.status, out.error, out.failed_stage) == ("queued", None, None)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert (a.status, a.pending_interrupt["kind"]) == ("needs_input", "plan_approval")
    assert (a.error, a.failed_stage) == (None, None)
    roles = [c[0] for c in llm.calls]
    assert roles.count("query_gen") == 3
    assert roles.count("query_select") == 1


async def test_retry_without_checkpoint_starts_the_run(make_manager, graph):
    search = FakeSearch([[good_hit()]])
    m, repo, _ = make_manager(script(), search=search)
    a = await new_article(repo)
    await repo.update_article(a.id, status="failed", failed_stage=1, error=INTERRUPTED)
    assert not (await graph.aget_state(thread(a.id))).values
    out = await asyncio.wait_for(m.retry(a.id), TIMEOUT)
    assert (out.status, out.error, out.failed_stage) == ("queued", None, None)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert (a.status, a.pending_interrupt["kind"]) == ("needs_input", "plan_approval")
    assert a.plan_md == "PLAN"
    # Started from the topic: the research ran.
    assert [queries for queries, _, _ in search.calls] == [["s"]]
    assert (await graph.aget_state(thread(a.id))).values["user_topic"] == "AI video"


async def test_retry_conflicts_unless_failed(make_manager):
    search = BlockingSearch([[good_hit()], [good_hit()]])
    m, repo, _ = make_manager(two_runs(), search=search)

    async def refused(article_id):
        before = await repo.get_article(article_id)
        with pytest.raises(Conflict):
            await asyncio.wait_for(m.retry(article_id), TIMEOUT)
        after = await repo.get_article(article_id)
        assert (after.status, after.updated_at) == (before.status, before.updated_at)

    # Running; then a row that reads failed while its task still runs.
    a = await new_article(repo)
    await m.start(a.id)
    await entered(search)
    await refused(a.id)
    await repo.update_article(a.id, status="failed", error="boom", failed_stage=1)
    await refused(a.id)
    search.release.set()
    await finish(m, a.id)
    # Waiting for input.
    assert (await repo.get_article(a.id)).status == "needs_input"
    await refused(a.id)
    # Completed, editing, cancelled.
    for status in ("completed", "editing", "cancelled"):
        x = await new_article(repo, status)
        await repo.update_article(x.id, status=status)
        await refused(x.id)
        assert not m.is_running(x.id)
    with pytest.raises(KeyError):
        await m.retry(uuid4())

    # Two retries at once: one goes through.
    f = await new_article(repo, "Robots")
    await repo.update_article(f.id, status="failed", error="boom", failed_stage=1)
    results = await asyncio.wait_for(
        asyncio.gather(m.retry(f.id), m.retry(f.id), return_exceptions=True), TIMEOUT
    )
    assert sum(isinstance(r, Conflict) for r in results) == 1
    assert sum(isinstance(r, Article) for r in results) == 1
    await finish(m, f.id)
    assert (await repo.get_article(f.id)).status == "needs_input"


async def test_shutdown_marks_running_articles_failed_not_cancelled(make_manager):
    search = BlockingSearch([[good_hit()]])
    m, repo, _ = make_manager(script(), search=search)
    a = await new_article(repo)
    await m.start(a.id)
    await entered(search)
    assert (await repo.get_article(a.id)).status == "researching"
    await asyncio.wait_for(m.shutdown(), TIMEOUT)
    a = await repo.get_article(a.id)
    assert (a.status, a.error) == ("failed", INTERRUPTED)
    assert (a.failed_stage, a.pending_interrupt) == (1, None)
    assert all(x.text != "Cancelled." for x in await repo.messages(a.id))
    # The server comes back: a new manager, with a search that doesn't block.
    llm = FakeLLM(script())
    m2, _, _ = make_manager(llm=llm)
    out = await asyncio.wait_for(m2.retry(a.id), TIMEOUT)
    assert out.status == "queued"
    await finish(m2, a.id)
    a = await repo.get_article(a.id)
    assert (a.status, a.pending_interrupt["kind"]) == ("needs_input", "plan_approval")
    assert (a.error, a.failed_stage) == (None, None)
    # Carried on from the checkpoint: queries were not generated again.
    assert [c[0] for c in llm.calls] == ["analyser"]


async def test_recover_fails_live_rows(make_manager):
    m, repo, _ = make_manager(script())
    live = await new_article(repo)
    await repo.update_article(live.id, status="researching", stage=1)
    waiting = await new_article(repo, "Robots")
    question = {
        "kind": "plan_approval",
        "stage": 2,
        "message": "?",
        "options": [],
        "details": {},
    }
    await repo.update_article(
        waiting.id, status="needs_input", stage=2, pending_interrupt=question
    )
    before = await repo.get_article(waiting.id)
    assert await m.recover() == 1
    live = await repo.get_article(live.id)
    assert (live.status, live.error) == ("failed", INTERRUPTED)
    assert (live.failed_stage, live.pending_interrupt) == (1, None)
    assert await repo.get_article(waiting.id) == before


# --- revert: keep the previous version ------------------------------------------------

PASS = ok("_PASS_")
OLD = {"text": "OLD FEEDBACK", "author": "Ana"}
NEW = {"text": "NEW FEEDBACK", "author": "Ana"}
KEPT = "Kept the previous version."


class BlockingWriterLLM(FakeLLM):
    """A FakeLLM whose writer calls numbered in `block` (from 1) wait forever.

    `entered` is set when a blocked call starts waiting. A blocked call takes nothing
    from the script.
    """

    def __init__(self, llm_script: dict, block: set[int]) -> None:
        super().__init__(llm_script)
        self.block = block
        self.writer_calls = 0
        self.entered = asyncio.Event()

    async def call(self, role, messages, *, schema=None, thinking=None):
        if role == "writer":
            self.writer_calls += 1
            if self.writer_calls in self.block:
                self.entered.set()
                await asyncio.Event().wait()
        return await super().call(role, messages, schema=schema, thinking=thinking)


async def edit_pass(m, repo, article_id, feedback):
    """Send feedback on a completed article and wait for the pass to end."""
    await asyncio.wait_for(m.reply(article_id, dict(feedback)), TIMEOUT)
    await finish(m, article_id)
    return await repo.get_article(article_id)


async def failed_pass(m, repo, article_id=None):
    """A completed article (or `article_id`'s) whose edit pass failed in the writer."""
    if article_id is None:
        article_id = (await completed_article(m, repo)).id
    a = await edit_pass(m, repo, article_id, OLD)
    assert a.status == "failed" and a.completed_at is not None
    return a


async def revert(m, article_id):
    return await asyncio.wait_for(m.revert(article_id), TIMEOUT)


async def reverted(m, repo, article_id):
    """Revert, check the returned row, wait for the run; return the settled row."""
    out = await revert(m, article_id)
    assert (out.status, out.pending_interrupt, out.progress_note) == (
        "queued",
        None,
        "",
    )
    assert (out.error, out.failed_stage) == (None, None)
    await finish(m, article_id)
    return await repo.get_article(article_id)


def assert_finished(a, text="ARTICLE"):
    assert (a.status, a.stage, a.article_md) == ("completed", 6, text)
    assert a.pending_interrupt["kind"] == "finished"
    assert (a.error, a.failed_stage) == (None, None)


async def test_revert_after_failed_pass_restores_the_finished_article(make_manager):
    llm = FakeLLM(script(writer=[ok("ARTICLE"), RuntimeError("boom")]))
    m, repo, _ = make_manager(llm=llm)
    a = await failed_pass(m, repo)
    assert a.error is not None
    calls = len(llm.calls)

    a = await reverted(m, repo, a.id)

    assert_finished(a)
    assert len(llm.calls) == calls  # no model call
    msgs = await repo.messages(a.id)
    assert ("system", KEPT) in [(x.role, x.text) for x in msgs]
    assert msgs[-1].role == "agent" and msgs[-1].text == a.pending_interrupt["message"]
    assert not m.is_running(a.id)


async def test_feedback_after_revert_reaches_the_writer_alone(make_manager):
    llm = FakeLLM(
        script(
            writer=[ok("ARTICLE"), RuntimeError("boom"), ok("ARTICLE NEW")],
            validator=[PASS, PASS],
        )
    )
    m, repo, _ = make_manager(llm=llm)
    a = await failed_pass(m, repo)
    await reverted(m, repo, a.id)

    a = await edit_pass(m, repo, a.id, NEW)

    last_writer = [c for c in llm.calls if c[0] == "writer"][-1]
    assert "NEW FEEDBACK" in str(last_writer[2])
    assert "OLD FEEDBACK" not in str(last_writer[2])
    assert_finished(a, "ARTICLE NEW")


async def test_revert_a_pass_stopped_at_the_validator_question(make_manager):
    m, repo, _ = make_manager(
        script(
            writer=[ok("ARTICLE")],
            validator=[PASS, LLMOutputError("validator")],
        )
    )
    a = await completed_article(m, repo)
    a = await edit_pass(m, repo, a.id, {"option": "agent_review"})
    assert (a.status, a.pending_interrupt["kind"]) == ("needs_input", "validator_empty")
    assert a.completed_at is not None and a.article_md == "ARTICLE"

    a = await reverted(m, repo, a.id)

    assert_finished(a)


async def test_revert_after_two_finished_passes_lands_on_the_second(make_manager):
    m, repo, _ = make_manager(
        script(
            writer=[ok("ARTICLE"), ok("ARTICLE 2"), RuntimeError("boom")],
            validator=[PASS, PASS],
        )
    )
    a = await completed_article(m, repo)
    a = await edit_pass(m, repo, a.id, {"text": "first"})
    assert_finished(a, "ARTICLE 2")
    await failed_pass(m, repo, a.id)

    a = await reverted(m, repo, a.id)

    assert_finished(a, "ARTICLE 2")
    assert a.edit_round == 2  # two edit passes were started; a revert keeps the count


async def test_revert_then_fail_then_revert_again(make_manager):
    m, repo, _ = make_manager(
        script(writer=[ok("ARTICLE"), RuntimeError("boom"), RuntimeError("boom 2")])
    )
    a = await failed_pass(m, repo)
    assert_finished(await reverted(m, repo, a.id))
    await failed_pass(m, repo, a.id)  # the finished checkpoint is now a fork

    a = await reverted(m, repo, a.id)

    assert_finished(a)
    texts = [x.text for x in await repo.messages(a.id)]
    assert texts.count(KEPT) == 2


async def test_revert_while_a_pass_is_running_never_cancels_or_fails_the_article(
    make_manager,
):
    llm = BlockingWriterLLM(
        script(writer=[ok("ARTICLE"), ok("ARTICLE NEW")], validator=[PASS, PASS]),
        block={2},
    )
    m, repo, bus = make_manager(llm=llm)
    a = await completed_article(m, repo)
    await asyncio.wait_for(m.reply(a.id, dict(OLD)), TIMEOUT)
    await asyncio.wait_for(llm.entered.wait(), TIMEOUT)
    old_task = m._tasks[a.id]
    assert (await repo.get_article(a.id)).status == "editing"

    async with bus.subscribe(a.id) as q:
        a = await reverted(m, repo, a.id)
        events = drain(q)

    assert old_task.cancelled()
    assert_finished(a)
    assert a.status != "cancelled"
    statuses = {d["status"] for k, d in events if k == "article"}
    assert statuses == {"queued", "completed"}
    texts = [x.text for x in await repo.messages(a.id)]
    assert not any(INTERRUPTED in t for t in texts)
    assert "Cancelled." not in texts
    # A new edit pass works.
    a = await edit_pass(m, repo, a.id, NEW)
    assert_finished(a, "ARTICLE NEW")


async def test_revert_works_after_the_model_was_removed(make_manager):
    models = {
        "think-a": ep("think-a", use_for=["thinking"]),
        "fast-a": ep("fast-a", use_for=["fast"]),
    }
    m, repo, _ = make_manager(
        script(writer=[ok("ARTICLE"), RuntimeError("boom")]), models=models
    )
    a = await failed_pass(m, repo)
    models.pop("think-a")  # gone from models.json; the run context can't be built

    assert_finished(await reverted(m, repo, a.id))

    # Any pass that needs the model fails, and Retry fails the same way ...
    a = await edit_pass(m, repo, a.id, NEW)
    assert a.status == "failed"
    await m.retry(a.id)
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "failed"
    # ... but the revert still puts the finished article back.
    assert_finished(await reverted(m, repo, a.id))


async def test_revert_conflicts(make_manager):
    m, repo, _ = make_manager(script(writer=[ok("ARTICLE"), RuntimeError("boom")]))

    async def refused(article_id, message):
        before = await repo.get_article(article_id)
        with pytest.raises(Conflict, match=message):
            await revert(m, article_id)
        after = await repo.get_article(article_id)
        assert (after.status, after.updated_at) == (before.status, before.updated_at)
        assert not m.is_running(article_id)

    # Never finished: waiting at plan approval.
    a = await at_plan_approval(m, repo)
    await refused(a.id, "Nothing to revert: the article has not finished yet")
    # Completed: nothing to go back from.
    await approve(m, a.id)
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "completed"
    await refused(a.id, "The article is already at its last finished version")
    # Cancelled.
    c = await new_article(repo, "Drones")
    await repo.update_article(c.id, status="cancelled", completed_at=datetime.now(UTC))
    await refused(c.id, "The article is already cancelled")
    # Finished once by the row, but its thread has no finished checkpoint.
    x = await new_article(repo, "Robots")
    await repo.update_article(
        x.id,
        status="failed",
        error="boom",
        failed_stage=4,
        completed_at=datetime.now(UTC),
    )
    await refused(x.id, "There is no finished version to go back to")
    with pytest.raises(KeyError):
        await m.revert(uuid4())

    # Two reverts at once: one goes through.
    await failed_pass(m, repo, a.id)
    results = await asyncio.wait_for(
        asyncio.gather(m.revert(a.id), m.revert(a.id), return_exceptions=True), TIMEOUT
    )
    assert sum(isinstance(r, Conflict) for r in results) == 1
    assert sum(isinstance(r, Article) for r in results) == 1
    await finish(m, a.id)
    assert_finished(await repo.get_article(a.id))
    texts = [x.text for x in await repo.messages(a.id)]
    assert texts.count(KEPT) == 1


async def test_no_command_is_ever_sent_with_a_checkpoint_id(make_manager, monkeypatch):
    m, repo, _ = make_manager(
        script(
            writer=[ok("ARTICLE"), RuntimeError("boom"), ok("ARTICLE NEW")],
            validator=[PASS, PASS],
        )
    )
    sent: list[tuple] = []
    original = m._graph.astream

    def spy(graph_input, config, **kw):
        sent.append((graph_input, config))
        return original(graph_input, config, **kw)

    monkeypatch.setattr(m._graph, "astream", spy)
    a = await failed_pass(m, repo)
    await reverted(m, repo, a.id)
    assert_finished(await edit_pass(m, repo, a.id, NEW), "ARTICLE NEW")

    at_checkpoint = [(i, c) for i, c in sent if c["configurable"].get("checkpoint_id")]
    assert at_checkpoint  # the revert addressed the finished checkpoint
    assert all(i is None for i, _ in at_checkpoint)
    assert any(isinstance(i, Command) for i, _ in sent)  # replies were sent too


async def test_stream_refuses_a_command_with_a_checkpoint_id(make_manager):
    m, repo, _ = make_manager(script())
    a = await new_article(repo)
    config = {"configurable": {"thread_id": str(a.id), "checkpoint_id": "x"}}
    run = _Run(a.id, article=a)
    with pytest.raises(RuntimeError, match="Never resume a command from a checkpoint"):
        await m._stream(run, make_ctx(), Command(resume=NO_REPLY), config)


async def test_shutdown_after_a_revert_still_marks_the_next_run_interrupted(
    make_manager,
):
    llm = BlockingWriterLLM(script(writer=[ok("ARTICLE")]), block={2, 3})
    m, repo, _ = make_manager(llm=llm)
    a = await completed_article(m, repo)
    # A running pass, reverted (its task is cancelled for the revert).
    await asyncio.wait_for(m.reply(a.id, dict(OLD)), TIMEOUT)
    await asyncio.wait_for(llm.entered.wait(), TIMEOUT)
    assert_finished(await reverted(m, repo, a.id))
    # A new pass, running when the server stops.
    llm.entered.clear()
    await asyncio.wait_for(m.reply(a.id, dict(NEW)), TIMEOUT)
    await asyncio.wait_for(llm.entered.wait(), TIMEOUT)

    await asyncio.wait_for(m.shutdown(), TIMEOUT)

    a = await repo.get_article(a.id)
    assert (a.status, a.error) == ("failed", INTERRUPTED)
    last = (await repo.messages(a.id))[-1]
    assert last.role == "system" and last.text.endswith(INTERRUPTED)


async def test_shutdown_during_a_revert_that_stopped_a_pass_marks_it_interrupted(
    make_manager, monkeypatch
):
    llm = BlockingWriterLLM(script(writer=[ok("ARTICLE")]), block={2})
    m, repo, _ = make_manager(llm=llm)
    a = await completed_article(m, repo)
    await asyncio.wait_for(m.reply(a.id, dict(OLD)), TIMEOUT)
    await asyncio.wait_for(llm.entered.wait(), TIMEOUT)
    # The revert's own run (the one addressed at a checkpoint) hangs.
    reached = asyncio.Event()
    original = m._graph.astream

    async def stuck():
        reached.set()
        await asyncio.Event().wait()
        yield  # pragma: no cover

    def spy(graph_input, config, **kw):
        if config["configurable"].get("checkpoint_id"):
            return stuck()
        return original(graph_input, config, **kw)

    monkeypatch.setattr(m._graph, "astream", spy)
    assert (await revert(m, a.id)).status == "queued"
    await asyncio.wait_for(reached.wait(), TIMEOUT)

    await asyncio.wait_for(m.shutdown(), TIMEOUT)

    a = await repo.get_article(a.id)
    assert (a.status, a.error) == ("failed", INTERRUPTED)
    # After the restart, the revert can be asked for again.
    monkeypatch.undo()
    m2, _, _ = make_manager(llm=llm)
    assert_finished(await reverted(m2, repo, a.id))


# --- Cancel during an edit pass: a finished article is never cancelled ---------------

ROUTED_TO_CANCEL = ok(parsed=RoutedReply(option="cancel"))
STOP = {"text": "Stop this, please", "author": "Ana"}


async def at_editor_empty_output(m, repo):
    """A finished article whose edit pass stopped at `empty_output` (offers Cancel)."""
    a = await completed_article(m, repo)
    a = await edit_pass(m, repo, a.id, OLD)
    assert (a.status, a.pending_interrupt["kind"]) == ("needs_input", "empty_output")
    assert "cancel" in [o["id"] for o in a.pending_interrupt["options"]]
    assert a.completed_at is not None
    return a


def editor_empty_script(**extra: list) -> dict:
    # FakeLLM bypasses the LLM wrapper, so the writer raises LLMOutputError itself.
    return script(**{"writer": [ok("ARTICLE"), LLMOutputError("writer")], **extra})


async def test_cancel_option_on_a_finished_article_is_a_bad_reply(make_manager):
    m, repo, _ = make_manager(editor_empty_script())
    a = await at_editor_empty_output(m, repo)
    before = await repo.get_article(a.id)

    with pytest.raises(BadReply, match="Keep previous version"):
        await asyncio.wait_for(m.reply(a.id, {"option": "cancel"}), TIMEOUT)

    assert await repo.get_article(a.id) == before
    assert not m.is_running(a.id)


async def test_cancel_through_free_text_on_a_finished_article_keeps_it(make_manager):
    llm = FakeLLM(
        editor_empty_script(
            router=[ROUTED_TO_CANCEL],
            writer=[ok("ARTICLE"), LLMOutputError("writer"), ok("ARTICLE NEW")],
            validator=[PASS, PASS],
        )
    )
    m, repo, bus = make_manager(llm=llm)
    a = await at_editor_empty_output(m, repo)
    calls = len(llm.calls)

    async with bus.subscribe(a.id) as q:
        await asyncio.wait_for(m.reply(a.id, dict(STOP)), TIMEOUT)
        task = m._tasks[a.id]
        await finish(m, a.id)
        events = drain(q)

    assert not task.cancelled()
    a = await repo.get_article(a.id)
    assert_finished(a)
    # The router call (free text to Cancel) is the only model call of this run.
    assert [c[0] for c in llm.calls[calls:]] == ["router"]
    assert "cancelled" not in {d["status"] for k, d in events if k == "article"}
    texts = [x.text for x in await repo.messages(a.id)]
    assert KEPT in texts and "Cancelled." not in texts
    assert texts[-1] == a.pending_interrupt["message"]
    # The article takes new feedback as usual.
    assert_finished(await edit_pass(m, repo, a.id, NEW), "ARTICLE NEW")


@pytest.mark.parametrize(
    "breaks",
    ["no_finished_checkpoint", "put_back_run_fails", "put_back_run_asks_nothing"],
)
async def test_cancel_on_a_finished_article_that_cannot_be_put_back_fails_it(
    make_manager, monkeypatch, breaks
):
    m, repo, _ = make_manager(editor_empty_script(router=[ROUTED_TO_CANCEL]))
    a = await at_editor_empty_output(m, repo)
    if breaks == "no_finished_checkpoint":

        async def none(graph, article_id):
            return None

        monkeypatch.setattr("blog_agent.runs.manager.finished_checkpoint", none)
    else:
        original = m._graph.astream

        async def nothing():
            return
            yield  # pragma: no cover

        def spy(graph_input, config, **kw):
            if config["configurable"].get("checkpoint_id"):
                if breaks == "put_back_run_fails":
                    raise RuntimeError("the put-back run broke")
                return nothing()  # the head keeps the failed task: no question
            return original(graph_input, config, **kw)

        monkeypatch.setattr(m._graph, "astream", spy)

    await asyncio.wait_for(m.reply(a.id, dict(STOP)), TIMEOUT)
    await finish(m, a.id)

    a = await repo.get_article(a.id)
    assert a.status == "failed" and a.completed_at is not None
    assert "Keep previous version" in a.error
    assert a.pending_interrupt is None
    texts = [x.text for x in await repo.messages(a.id)]
    assert "Cancelled." not in texts
    assert texts[-1].startswith("Failed at ") and "Keep previous version" in texts[-1]
    # Keep previous version is the way out (when there is a version to go back to).
    if breaks != "no_finished_checkpoint":
        monkeypatch.undo()
        assert_finished(await reverted(m, repo, a.id))


@pytest.mark.parametrize(
    ("q", "option", "editing", "expected"),
    [
        ({"kind": "plan_approval", "stage": 2}, "approve", False, (3, "writing")),
        ({"kind": "plan_approval", "stage": 2}, "approve", True, (3, "editing")),
        ({"kind": "plan_approval", "stage": 2}, None, False, (1, "researching")),
        ({"kind": "max_cycles", "stage": 1}, "write_anyway", False, (3, "writing")),
        (
            {"kind": "max_cycles", "stage": 1},
            "one_more_round",
            False,
            (None, "researching"),
        ),
        ({"kind": "no_queries", "stage": 1}, "retry", False, (None, "researching")),
        (
            {"kind": "validator_empty", "stage": 5},
            "finish",
            False,
            (None, "validating"),
        ),
        (
            {"kind": "validator_empty", "stage": 5},
            "retry_no_thinking",
            True,
            (None, "editing"),
        ),
    ],
)
def test_stage_after_reply(q, option, editing, expected):
    assert stage_after_reply(q, option, editing=editing) == expected


# --- monthly spend cap ------------------------------------------------------------

CAP = 50.0
LOCAL_MODELS = {
    "think-a": ep(
        "think-a",
        use_for=["thinking"],
        local=True,
        price_in_per_mtok=None,
        price_out_per_mtok=None,
    ),
    "fast-a": ep(
        "fast-a",
        use_for=["fast"],
        local=True,
        price_in_per_mtok=None,
        price_out_per_mtok=None,
    ),
}
CAP_MESSAGE = (
    "Monthly budget reached ($60.00 of $50.00). "
    "Articles using only local models still work."
)


async def overspend(repo, article_id, amount=60.0):
    await repo.add_llm_call(article_id, "writer", "think-a", 1, 1, amount)


async def assert_untouched(repo, before):
    after = await repo.get_article(before.id)
    assert (after.status, after.pending_interrupt) == (
        before.status,
        before.pending_interrupt,
    )


async def test_reply_refused_at_cap_for_paid_article(make_manager):
    m, repo, _ = make_manager(script(), spend_cap=CAP)
    a = await at_plan_approval(m, repo)
    await overspend(repo, a.id)
    before = await repo.get_article(a.id)
    n_msgs = len(await repo.messages(a.id))
    with pytest.raises(Conflict) as exc:
        await m.reply(a.id, dict(APPROVE))
    assert str(exc.value) == CAP_MESSAGE
    await assert_untouched(repo, before)
    assert len(await repo.messages(a.id)) == n_msgs
    assert not m.is_running(a.id)


async def test_feedback_and_agent_review_refused_at_cap(make_manager):
    m, repo, _ = make_manager(script(), spend_cap=CAP)
    a = await completed_article(m, repo)
    await overspend(repo, a.id)
    for reply in (
        {"text": "Shorter, please", "author": "Nick"},
        {"option": "agent_review", "author": "Nick"},
    ):
        with pytest.raises(Conflict, match="Monthly budget reached"):
            await m.reply(a.id, reply)
        await assert_untouched(repo, a)


async def test_reply_cancel_allowed_at_cap(make_manager):
    m, repo, _ = make_manager(no_queries_script(), spend_cap=CAP)
    a = await at_no_queries(m, repo)
    await overspend(repo, a.id)
    await m.reply(a.id, {"option": "cancel", "author": "Nick"})
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "cancelled"


async def test_retry_refused_at_cap(make_manager):
    m, repo, _ = make_manager(script(query_select=[ValueError("boom")]), spend_cap=CAP)
    a = await new_article(repo)
    await m.start(a.id)
    await finish(m, a.id)
    await overspend(repo, a.id)
    with pytest.raises(Conflict, match="Monthly budget reached"):
        await m.retry(a.id)
    assert (await repo.get_article(a.id)).status == "failed"
    assert not m.is_running(a.id)


async def test_local_article_not_refused_at_cap(make_manager):
    m, repo, _ = make_manager(script(), models=LOCAL_MODELS, spend_cap=CAP)
    a = await at_plan_approval(m, repo)
    await overspend(repo, a.id)
    out = await approve(m, a.id)
    assert out.status == "writing"
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "completed"


async def test_running_article_not_stopped_at_cap(make_manager):
    search = BlockingSearch([[good_hit()]])
    m, repo, _ = make_manager(script(), search=search, spend_cap=CAP)
    a = await new_article(repo)
    await m.start(a.id)
    await entered(search)
    await overspend(repo, a.id)
    search.release.set()
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "needs_input"


async def test_no_cap_never_refuses(make_manager):
    m, repo, _ = make_manager(script())
    a = await at_plan_approval(m, repo)
    await overspend(repo, a.id, 1000.0)
    assert m.spend_cap is None
    await approve(m, a.id)
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "completed"


async def test_queued_paid_run_rechecked_when_it_gets_a_slot(make_manager):
    """A burst of accepted requests waits in an unbounded queue: each is re-checked
    when its slot comes, so the overshoot stays within the runs already running."""
    search = BlockingSearch([[good_hit()], [good_hit()]])
    m, repo, bus = make_manager(
        two_runs(), search=search, max_concurrent=1, spend_cap=CAP
    )
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    async with bus.subscribe(second.id) as q:
        await m.start(second.id)
        await until_status(q, "queued")
    await overspend(repo, first.id)
    search.release.set()
    await finish(m, first.id)
    await finish(m, second.id)
    assert (await repo.get_article(first.id)).status == "needs_input"
    b = await repo.get_article(second.id)
    assert (b.status, b.error) == ("failed", CAP_MESSAGE)
    assert search.entries == 1  # the queued run never started its research


async def test_finish_allowed_at_cap(make_manager):
    """Finish the article as is (validator_empty) calls no model: never refused."""
    from blog_agent.llm.types import EmptyLLMOutput

    m, repo, _ = make_manager(
        script(validator=[EmptyLLMOutput("validator")] * 2), spend_cap=CAP
    )
    a = await at_plan_approval(m, repo)
    await approve(m, a.id)
    await finish(m, a.id)
    a = await repo.get_article(a.id)
    assert a.pending_interrupt["kind"] == "validator_empty"
    await overspend(repo, a.id)
    await m.reply(a.id, {"option": "finish", "author": "Nick"})
    await finish(m, a.id)
    assert (await repo.get_article(a.id)).status == "completed"
