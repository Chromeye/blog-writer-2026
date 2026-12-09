"""GET/PUT/reset for the app settings."""

from fastapi import APIRouter

from blog_agent.api.deps import Deps, unprocessable
from blog_agent.runs.settings import (
    AppSettings,
    ModelCheckError,
    check_models,
    default_settings,
    settings_from_data,
)

router = APIRouter()


@router.get("/settings")
async def get_settings(deps: Deps) -> AppSettings:
    return settings_from_data(await deps.repo.load_settings_data(), deps.models)


@router.put("/settings")
async def put_settings(body: AppSettings, deps: Deps) -> AppSettings:
    try:
        check_models(body, deps.models)
    except ModelCheckError as exc:
        raise unprocessable(["body", exc.field], str(exc)) from exc
    await deps.repo.save_settings_data(body.model_dump())
    return body


@router.post("/settings/reset")
async def reset_settings(deps: Deps) -> AppSettings:
    await deps.repo.delete_settings_data()
    return default_settings(deps.models)
