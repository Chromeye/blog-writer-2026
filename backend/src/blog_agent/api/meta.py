"""Models, companies, usage and health."""

import re
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from blog_agent.api.deps import Deps

router = APIRouter()

_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


@router.get("/models")
async def list_models(deps: Deps) -> list[dict]:
    return [
        {"id": m.id, "label": m.label, "local": m.local, "use_for": list(m.use_for)}
        for m in deps.models.values()
    ]


@router.get("/companies")
async def list_companies(deps: Deps) -> list[str]:
    return deps.tone.companies()


@router.get("/usage")
async def usage(deps: Deps, month: str | None = None) -> dict:
    if month is None:
        now = datetime.now(UTC)
        year, mon = now.year, now.month
    else:
        m = _MONTH.match(month)
        if m is None:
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


@router.get("/health", response_model=None)
async def health(deps: Deps) -> dict | JSONResponse:
    try:
        await deps.repo.ping()
    except Exception:  # noqa: BLE001 - any failure means the database is unreachable
        return JSONResponse({"status": "db_unreachable"}, status_code=503)
    return {"status": "ok"}
