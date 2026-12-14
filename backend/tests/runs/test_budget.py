from datetime import UTC, datetime

import pytest

from blog_agent.db.repo import Repo
from blog_agent.llm.registry import ModelChoice
from blog_agent.runs.budget import (
    Budget,
    is_paid,
    paid_call_refusal,
    reached_message,
    read_budget,
)
from tests.fakes import ep

CHOICE = ModelChoice("think-a", "fast-a")
MODELS = {
    "cloud": ep("cloud"),
    "loc": ep("loc", local=True, price_in_per_mtok=None, price_out_per_mtok=None),
}


@pytest.mark.parametrize(
    ("spent", "cap", "state"),
    [
        (100.0, None, "none"),
        (39.99, 50.0, "ok"),
        (40.0, 50.0, "warning"),
        (50.0, 50.0, "reached"),
        (60.0, 50.0, "reached"),
        (0.0, 0.0, "reached"),
    ],
)
def test_state(spent, cap, state):
    assert Budget("2026-12", spent, cap).state == state


def test_is_paid():
    assert is_paid(MODELS, ["loc", "loc"]) is False
    assert is_paid(MODELS, ["loc", "cloud"]) is True
    assert is_paid(MODELS, ["gone"]) is False


def test_reached_message():
    assert reached_message(Budget("2026-12", 50.123, 50.0)) == (
        "Monthly budget reached ($50.12 of $50.00). "
        "Articles using only local models still work."
    )


async def _spend(repo: Repo, *amounts: float) -> None:
    a = await repo.create_article("t", "c", "", CHOICE)
    for amount in amounts:
        await repo.add_llm_call(a.id, "writer", "cloud", 10, 2, amount)


@pytest.mark.pg
async def test_read_budget_sums_this_month(pool):
    repo = Repo(pool)
    await _spend(repo, 10.0, 5.5)
    b = await read_budget(repo, 50.0)
    now = datetime.now(UTC)
    assert b.month == f"{now.year:04d}-{now.month:02d}"
    assert b.spent_usd == pytest.approx(15.5)
    assert b.cap_usd == 50.0


@pytest.mark.pg
async def test_read_budget_ignores_last_month(pool):
    repo = Repo(pool)
    await _spend(repo, 10.0)
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE llm_calls SET created_at = created_at - interval '40 days'"
        )
    assert (await read_budget(repo, 50.0)).spent_usd == 0.0


@pytest.mark.pg
async def test_paid_call_refusal(pool):
    repo = Repo(pool)
    await _spend(repo, 9.99)
    assert await paid_call_refusal(repo, MODELS, 10.0, ["cloud", "loc"]) is None
    await _spend(repo, 0.01)
    assert await paid_call_refusal(repo, MODELS, 10.0, ["cloud", "loc"]) == (
        "Monthly budget reached ($10.00 of $10.00). "
        "Articles using only local models still work."
    )
    assert await paid_call_refusal(repo, MODELS, 10.0, ["loc", "loc"]) is None
    assert await paid_call_refusal(repo, MODELS, None, ["cloud"]) is None
