"""Monthly spend cap: the month's LLM spend and whether a paid call may start.

The cap (`MONTHLY_SPEND_CAP_USD`) only limits articles that use a paid model; local
models cost nothing in our accounting. Spend is `llm_calls.cost_usd` for the calendar
month in UTC (the same window as `GET /api/usage`). Tavily isn't counted.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from blog_agent.db.repo import Repo
from blog_agent.llm.registry import ModelEntry

WARN_AT = 0.8

BudgetState = Literal["none", "ok", "warning", "reached"]


@dataclass(frozen=True)
class Budget:
    month: str  # "YYYY-MM"
    spent_usd: float
    cap_usd: float | None

    @property
    def state(self) -> BudgetState:
        if self.cap_usd is None:
            return "none"
        if self.spent_usd >= self.cap_usd:
            return "reached"
        if self.spent_usd >= WARN_AT * self.cap_usd:
            return "warning"
        return "ok"


def is_paid(models: Mapping[str, ModelEntry], model_ids: Iterable[str]) -> bool:
    """True if any id is a non-local model. An unknown id is not paid: the model
    check refuses it elsewhere."""
    return any(i in models and not models[i].local for i in model_ids)


async def read_budget(
    repo: Repo, cap: float | None, now: datetime | None = None
) -> Budget:
    now = now or datetime.now(UTC)
    rows = await repo.usage_for_month(now.year, now.month)
    return Budget(
        month=f"{now.year:04d}-{now.month:02d}",
        spent_usd=sum(r.cost_usd for r in rows),
        cap_usd=cap,
    )


def reached_message(b: Budget) -> str:
    return (
        f"Monthly budget reached (${b.spent_usd:.2f} of ${b.cap_usd or 0:.2f}). "
        "Articles using only local models still work."
    )


async def paid_call_refusal(
    repo: Repo,
    models: Mapping[str, ModelEntry],
    cap: float | None,
    model_ids: Iterable[str],
) -> str | None:
    """The refusal message if a call for these models must be refused, else None."""
    if cap is None or not is_paid(models, model_ids):
        return None
    b = await read_budget(repo, cap)
    return reached_message(b) if b.state == "reached" else None
