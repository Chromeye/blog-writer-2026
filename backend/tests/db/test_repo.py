import os
from datetime import UTC, datetime

import pytest

from blog_agent.db.models import Counters
from blog_agent.db.repo import Repo
from blog_agent.llm.registry import ModelChoice
from blog_agent.persistence import open_pool

pytestmark = pytest.mark.pg

CHOICE = ModelChoice("think-a", "fast-a")


async def test_create_and_get(pool):
    repo = Repo(pool)
    a = await repo.create_article("AI video", "streameye", "Nick", CHOICE)
    assert (a.status, a.stage, a.title, a.thinking_model) == (
        "queued",
        1,
        "AI video",
        "think-a",
    )
    assert await repo.get_article(a.id) == a


async def test_update_rejects_unknown_columns(pool):
    a = await Repo(pool).create_article("t", "c", "", CHOICE)
    with pytest.raises(ValueError):
        await Repo(pool).update_article(a.id, **{"status; drop table articles": "x"})
    with pytest.raises(ValueError):
        await Repo(pool).update_article(a.id, cost_usd=1.0)


async def test_kept_feedback_round_trip(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    assert a.kept_feedback_md == ""
    b = await repo.update_article(a.id, kept_feedback_md="- fix A")
    assert b.kept_feedback_md == "- fix A"


async def test_update_jsonb_and_updated_at(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    q = {
        "kind": "plan_approval",
        "stage": 2,
        "message": "m",
        "options": [],
        "details": {},
    }
    b = await repo.update_article(
        a.id,
        status="needs_input",
        pending_interrupt=q,
        sources=[{"title": "T", "url": "u", "score": 0.9}],
    )
    assert b.pending_interrupt == q and b.sources[0]["url"] == "u"
    assert b.updated_at > a.updated_at


async def test_list_filter_sort_and_counters(pool):
    repo = Repo(pool)
    for topic, status in [
        ("Beta", "completed"),
        ("alpha", "researching"),
        ("Gamma", "failed"),
    ]:
        a = await repo.create_article(topic, "streameye", "Ann", CHOICE)
        await repo.update_article(a.id, status=status)
    assert [s.title for s in await repo.list_articles(None, "title_asc")] == [
        "alpha",
        "Beta",
        "Gamma",
    ]
    assert [s.title for s in await repo.list_articles("ALP", "date_desc")] == ["alpha"]
    assert [s.title for s in await repo.list_articles("100%", "date_desc")] == []
    assert await repo.counters() == Counters(total=3, in_progress=1)


async def test_summary_pending_kind(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    await repo.update_article(
        a.id,
        status="needs_input",
        pending_interrupt={
            "kind": "plan_approval",
            "stage": 2,
            "message": "?",
            "options": [],
            "details": {},
        },
    )
    [s] = await repo.list_articles(None, "date_desc")
    assert s.pending_kind == "plan_approval"
    b = await repo.create_article("u", "c", "", CHOICE)
    summaries = {x.id: x for x in await repo.list_articles(None, "date_desc")}
    assert summaries[b.id].pending_kind is None


async def test_messages_in_order(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    opts = [{"id": "approve", "label": "Approve"}]
    await repo.add_message(a.id, "agent", "plan ready", options=opts)
    await repo.add_message(a.id, "user", "ok", author="Nick", chosen_option="approve")
    await repo.add_message(a.id, "system", "done")
    msgs = await repo.messages(a.id)
    assert [m.role for m in msgs] == ["agent", "user", "system"]
    assert msgs[0].options == opts and msgs[0].chosen_option is None
    assert (msgs[1].author, msgs[1].chosen_option) == ("Nick", "approve")
    assert msgs[0].id < msgs[1].id < msgs[2].id


async def test_settings_round_trip(pool):
    repo = Repo(pool)
    assert await repo.load_settings_data() is None
    await repo.save_settings_data({"word_target": 1500})
    await repo.save_settings_data({"word_target": 1800})
    assert await repo.load_settings_data() == {"word_target": 1800}
    await repo.delete_settings_data()
    assert await repo.load_settings_data() is None


async def test_usage_totals_on_article_and_summary(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    assert (a.input_tokens, a.cost_usd) == (0, 0.0)
    await repo.add_llm_call(a.id, "writer", "think-a", 1000, 200, 0.012)
    await repo.add_llm_call(a.id, "router", "fast-a", 50, 5, 0.0)
    a = await repo.get_article(a.id)
    assert (a.input_tokens, a.output_tokens, a.cost_usd) == (
        1050,
        205,
        pytest.approx(0.012),
    )
    assert (await repo.list_articles(None, "date_desc"))[0].cost_usd == pytest.approx(
        0.012
    )
    b = await repo.update_article(a.id, status="writing")
    assert b.input_tokens == 1050


async def test_delete_keeps_spend(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    await repo.add_message(a.id, "agent", "hi")
    await repo.add_llm_call(a.id, "writer", "think-a", 1000, 200, 0.012)
    assert await repo.delete_article(a.id) is True
    assert await repo.get_article(a.id) is None and await repo.messages(a.id) == []
    assert await repo.delete_article(a.id) is False
    now = datetime.now(UTC)
    [u] = await repo.usage_for_month(now.year, now.month)
    assert (u.model_id, u.calls, u.cost_usd) == ("think-a", 1, pytest.approx(0.012))


async def test_usage_for_month_excludes_other_months(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    await repo.add_llm_call(a.id, "writer", "think-a", 10, 2, 0.5)
    now = datetime.now(UTC)
    assert len(await repo.usage_for_month(now.year, now.month)) == 1
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE llm_calls SET created_at = created_at - interval '40 days'"
        )
    assert await repo.usage_for_month(now.year, now.month) == []


async def test_ping(pool):
    await Repo(pool).ping()


async def test_ping_uses_a_short_timeout():
    seen = {}

    class Conn:
        async def execute(self, _sql):
            return None

    class Ctx:
        async def __aenter__(self):
            return Conn()

        async def __aexit__(self, *exc):
            return False

    class FakePool:
        def connection(self, **kw):
            seen.update(kw)
            return Ctx()

    await Repo(FakePool()).ping()  # type: ignore[arg-type]
    assert 0 < seen["timeout"] <= 5


async def test_fail_interrupted(pool):
    repo = Repo(pool)
    live = ["queued", "researching", "writing", "validating", "editing"]
    other = ["needs_input", "completed", "failed", "cancelled"]
    ids = {}
    for i, status in enumerate(live + other):
        a = await repo.create_article(status, "c", "", CHOICE)
        await repo.update_article(
            a.id,
            status=status,
            stage=i % 6 + 1,
            pending_interrupt=(
                {
                    "kind": "no_queries",
                    "stage": 1,
                    "message": "?",
                    "options": [],
                    "details": {},
                }
                if status == "queued"
                else None
            ),
        )
        ids[status] = a.id
    before = {}
    for status in other:
        a = await repo.get_article(ids[status])
        before[status] = (a.error, a.failed_stage)
    assert await repo.fail_interrupted() == 5
    for status in live:
        a = await repo.get_article(ids[status])
        assert a.status == "failed"
        assert a.error == "Interrupted by a server restart"
        assert a.failed_stage == a.stage
        assert a.pending_interrupt is None
    for status in other:
        a = await repo.get_article(ids[status])
        assert a.status == status
        assert (a.error, a.failed_stage) == before[status]


async def _set_created_at(pool, instant):
    async with pool.connection() as conn:
        await conn.execute("UPDATE llm_calls SET created_at = %s", (instant,))


async def test_usage_month_boundaries_utc(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    await repo.add_llm_call(a.id, "writer", "think-a", 10, 2, 0.5)
    await _set_created_at(pool, datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC))
    assert len(await repo.usage_for_month(2026, 12)) == 1
    assert await repo.usage_for_month(2027, 1) == []
    await _set_created_at(pool, datetime(2027, 1, 1, 0, 0, 0, tzinfo=UTC))
    assert await repo.usage_for_month(2026, 12) == []
    assert len(await repo.usage_for_month(2027, 1)) == 1


async def test_usage_ordered_by_cost_desc(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    await repo.add_llm_call(a.id, "router", "cheap", 10, 1, 0.01)
    await repo.add_llm_call(a.id, "writer", "pricey", 10, 1, 0.50)
    await repo.add_llm_call(a.id, "writer", "pricey", 10, 1, 0.25)
    now = datetime.now(UTC)
    usage = await repo.usage_for_month(now.year, now.month)
    assert [u.model_id for u in usage] == ["pricey", "cheap"]
    assert usage[0].calls == 2 and usage[0].cost_usd == pytest.approx(0.75)


async def test_usage_month_independent_of_session_timezone(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    await repo.add_llm_call(a.id, "writer", "think-a", 10, 2, 0.5)
    # 23:30 UTC on 31 March is 01:30 on 1 April in Berlin (DST): a bound computed in
    # session time would misplace it.
    await _set_created_at(pool, datetime(2026, 3, 31, 23, 30, tzinfo=UTC))
    # One-connection pool, so the SET applies to the connection the repo uses.
    async with open_pool(os.environ["TEST_DATABASE_URL"], max_size=1) as berlin:
        async with berlin.connection() as conn:
            await conn.execute("SET TIME ZONE 'Europe/Berlin'")
            cur = await conn.execute("SHOW TimeZone")
            assert (await cur.fetchone())["TimeZone"] == "Europe/Berlin"
        brepo = Repo(berlin)
        assert len(await brepo.usage_for_month(2026, 3)) == 1
        assert await brepo.usage_for_month(2026, 4) == []
