import pytest

from blog_agent.db.migrate import migrate

pytestmark = pytest.mark.pg


async def test_migrate_is_idempotent(pool):
    assert await migrate(pool) == 3
    assert await migrate(pool) == 3


async def test_finished_rows_get_the_review_option(pool):
    from blog_agent.db.migrate import MIGRATIONS_DIR
    from blog_agent.db.repo import Repo
    from blog_agent.llm.registry import ModelChoice

    repo = Repo(pool)
    choice = ModelChoice("think-a", "fast-a")
    done = await repo.create_article("t", "c", "", choice)
    asking = await repo.create_article("t2", "c", "", choice)
    old_finished = {"kind": "finished", "stage": 6, "message": "m", "options": [], "details": {}}
    plan_q = {"kind": "plan_approval", "stage": 2, "message": "m", "options": [], "details": {}}
    await repo.update_article(done.id, pending_interrupt=old_finished)
    await repo.update_article(asking.id, pending_interrupt=plan_q)

    sql = next(MIGRATIONS_DIR.glob("0003_*.sql")).read_text()
    async with pool.connection() as conn:
        await conn.execute(sql)

    from blog_agent.graph.hitl import FINISHED_OPTIONS

    review = FINISHED_OPTIONS
    assert (await repo.get_article(done.id)).pending_interrupt["options"] == review
    assert (await repo.get_article(asking.id)).pending_interrupt["options"] == []
