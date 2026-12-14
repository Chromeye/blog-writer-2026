"""Models, companies, usage, budget and health."""

import re
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from blog_agent.api.deps import Deps
from blog_agent.runs.budget import BudgetState, read_budget

router = APIRouter()


class ModelInfo(BaseModel):
    id: str
    label: str
    local: bool
    use_for: list[str]


class UsageModelRow(BaseModel):
    model_id: str
    label: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class UsageReport(BaseModel):
    month: str
    total_cost_usd: float
    models: list[UsageModelRow]


class BudgetReport(BaseModel):
    month: str
    spent_usd: float
    cap_usd: float | None
    state: BudgetState


class Health(BaseModel):
    status: str


_MONTH = re.compile(r"([0-9]{4})-([0-9]{2})")


@router.get("/models", response_model=list[ModelInfo])
async def list_models(deps: Deps) -> list[dict]:
    return [
        {"id": m.id, "label": m.label, "local": m.local, "use_for": list(m.use_for)}
        for m in deps.models.values()
    ]


@router.get("/companies", response_model=list[str])
async def list_companies(deps: Deps) -> list[str]:
    return deps.tone.companies()


@router.get("/usage", response_model=UsageReport)
async def usage(deps: Deps, month: str | None = None) -> dict:
    if month is None:
        now = datetime.now(UTC)
        year, mon = now.year, now.month
    else:
        m = _MONTH.fullmatch(month)
        if m is None or not (2000 <= int(m[1]) <= 2999 and 1 <= int(m[2]) <= 12):
            raise HTTPException(status_code=422, detail="month must be YYYY-MM")
        year, mon = int(m[1]), int(m[2])
    rows = await deps.repo.usage_for_month(year, mon)
    return {
        "month": f"{year:04d}-{mon:02d}",
        "total_cost_usd": sum(r.cost_usd for r in rows),
        "models": [
            {
                "model_id": r.model_id,
                "label": deps.models[r.model_id].label
                if r.model_id in deps.models
                else r.model_id,
                "calls": r.calls,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "cost_usd": r.cost_usd,
            }
            for r in rows
        ],
    }


@router.get("/budget", response_model=BudgetReport)
async def budget(deps: Deps) -> BudgetReport:
    """This month's paid-model spend against MONTHLY_SPEND_CAP_USD (UTC month)."""
    b = await read_budget(deps.repo, deps.manager.spend_cap)
    return BudgetReport(
        month=b.month, spent_usd=b.spent_usd, cap_usd=b.cap_usd, state=b.state
    )


@router.get("/health", response_model=Health, responses={503: {"model": Health}})
async def health(deps: Deps) -> Health | JSONResponse:
    try:
        await deps.repo.ping()
    except Exception:  # noqa: BLE001 - any failure means the database is unreachable
        return JSONResponse({"status": "db_unreachable"}, status_code=503)
    return Health(status="ok")
