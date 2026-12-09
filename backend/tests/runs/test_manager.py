import asyncio
from datetime import UTC, datetime

import pytest

from blog_agent.llm.registry import ModelChoice
from blog_agent.runs.manager import Conflict
from tests.fakes import (
    BlockingSearch,
    UsageLLM,
    ep,
    gen,
    good_hit,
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
    out = await m.cancel(a.id)
    assert out.status == "cancelled"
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
    m, repo, _ = make_manager(two_runs(), search=search, max_concurrent=1)
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    await m.start(second.id)
    await asyncio.sleep(0.1)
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
    m, repo, _ = make_manager(two_runs(), search=search, max_concurrent=1)
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    await m.start(second.id)
    await asyncio.sleep(0.1)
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
    m, repo, _ = make_manager(two_runs(), search=search, max_concurrent=1)
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    await m.start(second.id)
    await asyncio.sleep(0.2)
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
    m, repo, _ = make_manager(two_runs(), search=search, max_concurrent=1)
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    await m.start(second.id)
    await asyncio.wait_for(m.delete(second.id), TIMEOUT)
    assert not m.is_running(second.id)
    assert await repo.get_article(second.id) is None
    search.release.set()
    await finish(m, first.id)
    assert (await repo.get_article(first.id)).status == "needs_input"


async def test_shutdown_fails_running_and_queued_runs(make_manager):
    search = BlockingSearch([[good_hit()], [good_hit()]])
    m, repo, _ = make_manager(two_runs(), search=search, max_concurrent=1)
    first, second = await new_article(repo), await new_article(repo, "Robots")
    await m.start(first.id)
    await entered(search)
    await m.start(second.id)
    await asyncio.sleep(0.1)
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
