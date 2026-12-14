"""Article endpoints: list, create, read, reply, retry, revert, cancel, delete, export."""

import json
import logging
import re
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field, StringConstraints

from blog_agent.api.deps import Deps, unprocessable
from blog_agent.db.models import (
    Article,
    ArticleSummary,
    ChatMessage,
    Counters,
    Sort,
    StepUsage,
)
from blog_agent.graph.hitl import HumanReply
from blog_agent.llm.registry import ModelChoice, RegistryError
from blog_agent.runs.budget import paid_call_refusal
from blog_agent.runs.manager import MAX_REPLY_CHARS, BadReply, Conflict
from blog_agent.runs.settings import ModelCheckError, check_models, settings_from_data

log = logging.getLogger(__name__)

router = APIRouter()

Stripped = StringConstraints(strip_whitespace=True)


class NewArticle(BaseModel):
    topic: Annotated[str, Stripped, Field(min_length=1, max_length=500)]
    company: str
    author: Annotated[str, Stripped, Field(max_length=100)] = ""


class Reply(BaseModel):
    option: str | None = None
    text: Annotated[str | None, Field(max_length=MAX_REPLY_CHARS)] = None
    author: Annotated[str | None, Field(max_length=100)] = None


class ArticleList(BaseModel):
    items: list[ArticleSummary]
    counters: Counters


class ArticleDetail(BaseModel):
    article: Article
    messages: list[ChatMessage]


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="No such article")


async def _article(deps: Deps, article_id: UUID) -> Article:
    article = await deps.repo.get_article(article_id)
    if article is None:
        raise _not_found()
    return article


@router.get("/articles")
async def list_articles(
    deps: Deps,
    q: str | None = None,
    sort: Annotated[Sort, Query()] = "date_desc",
) -> ArticleList:
    return ArticleList(
        items=await deps.repo.list_articles(q, sort),
        counters=await deps.repo.counters(),
    )


@router.post("/articles", status_code=201)
async def create_article(body: NewArticle, deps: Deps) -> Article:
    if body.company not in deps.tone.companies():
        raise unprocessable(["body", "company"], "Unknown company")
    try:
        settings = settings_from_data(await deps.repo.load_settings_data(), deps.models)
        check_models(settings, deps.models)
    except ModelCheckError as exc:
        raise unprocessable(["settings", exc.field], str(exc)) from exc
    except RegistryError as exc:
        raise unprocessable(["settings"], str(exc)) from exc
    refusal = await paid_call_refusal(
        deps.repo,
        deps.models,
        deps.manager.spend_cap,
        (settings.thinking_model, settings.fast_model),
    )
    if refusal is not None:
        raise HTTPException(status_code=409, detail=refusal)
    article = await deps.repo.create_article(
        body.topic,
        body.company,
        body.author,
        ModelChoice(settings.thinking_model, settings.fast_model),
    )
    try:
        await deps.manager.start(article.id)
    except Conflict:  # not expected for a new id; the article exists, so return it
        log.warning("start refused for a new article %s", article.id)
    return article


@router.get("/articles/{article_id}")
async def get_article(article_id: UUID, deps: Deps) -> ArticleDetail:
    article = await _article(deps, article_id)
    return ArticleDetail(article=article, messages=await deps.repo.messages(article_id))


@router.get("/articles/{article_id}/usage")
async def article_usage(article_id: UUID, deps: Deps) -> list[StepUsage]:
    """Model calls, tokens and spend for this article, per step (role) and model."""
    await _article(deps, article_id)
    return await deps.repo.usage_for_article(article_id)


@router.post("/articles/{article_id}/reply", status_code=202)
async def reply(article_id: UUID, body: Reply, deps: Deps) -> Article:
    await _article(deps, article_id)
    payload: HumanReply = {
        "option": body.option,
        "text": body.text,
        "author": body.author,
    }
    try:
        return await deps.manager.reply(article_id, payload)
    except KeyError:
        raise _not_found() from None
    except BadReply as exc:
        raise unprocessable(["body"], str(exc)) from exc
    except Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/articles/{article_id}/retry", status_code=202)
async def retry(article_id: UUID, deps: Deps) -> Article:
    await _article(deps, article_id)
    try:
        return await deps.manager.retry(article_id)
    except KeyError:
        raise _not_found() from None
    except Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/articles/{article_id}/revert", status_code=202)
async def revert(article_id: UUID, deps: Deps) -> Article:
    """Put a finished article that was being edited back at its last finished version."""
    await _article(deps, article_id)
    try:
        return await deps.manager.revert(article_id)
    except KeyError:
        raise _not_found() from None
    except Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/articles/{article_id}/cancel")
async def cancel(article_id: UUID, deps: Deps) -> Article:
    await _article(deps, article_id)
    try:
        return await deps.manager.cancel(article_id)
    except KeyError:
        raise _not_found() from None
    except Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/articles/{article_id}", status_code=204)
async def delete_article(article_id: UUID, deps: Deps) -> Response:
    await _article(deps, article_id)
    try:
        await deps.manager.delete(article_id)
    except KeyError:
        raise _not_found() from None
    except Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(status_code=204)


def _slug(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:80].strip("-")
    return slug or "article"


def _unicode_slug(title: str) -> str:
    slug = re.sub(r"[\W_]+", "-", title.lower()).strip("-")[:80].strip("-")
    return slug or "article"


def _disposition(title: str) -> str:
    """ASCII `filename` plus the RFC 5987 UTF-8 form, which keeps non-ASCII titles."""
    ascii_name = f'filename="{_slug(title)}.md"'
    utf8_name = quote(f"{_unicode_slug(title)}.md", safe="")
    return f"attachment; {ascii_name}; filename*=UTF-8''{utf8_name}"


def _q(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


@router.get(
    "/articles/{article_id}/export.md",
    response_class=Response,
    responses={200: {"content": {"text/markdown": {}}}},
)
async def export_markdown(article_id: UUID, deps: Deps) -> Response:
    a = await _article(deps, article_id)
    if not a.article_md:
        raise HTTPException(status_code=409, detail="The article has no text yet")
    date = (a.completed_at or a.created_at).strftime("%Y-%m-%d")
    lines = [
        "---",
        f"title: {_q(a.title)}",
        f"date: {_q(date)}",
        f"author: {_q(a.author)}",
        f"company: {_q(a.company)}",
        f"words: {a.word_count}",
    ]
    urls = [s["url"] for s in a.sources if s.get("url")]
    if urls:
        lines.append("sources:")
        lines.extend(f"  - {_q(u)}" for u in urls)
    lines += ["---", "", a.article_md]
    body = "\n".join(lines)
    if not body.endswith("\n"):
        body += "\n"
    return Response(
        content=body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": _disposition(a.title)},
    )
