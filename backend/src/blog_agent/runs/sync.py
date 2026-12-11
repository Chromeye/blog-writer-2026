"""Map graph state and node updates to `articles` columns. Pure functions."""

import re
from typing import Any

from blog_agent.db.models import Status

_WORD = re.compile(r"[^\W_][\w'’-]*")
_MARKER = re.compile(r"\[\d+\]")
_SOURCES = re.compile(r"^## Sources\s*$", re.MULTILINE | re.IGNORECASE)
_H1 = re.compile(r"^# (.+?)\s*$", re.MULTILINE)


def word_count(md: str) -> int:
    body = _SOURCES.split(md, maxsplit=1)[0]
    return len(_WORD.findall(_MARKER.sub("", body)))


def article_title(md: str) -> str | None:
    m = _H1.search(md)
    return (m.group(1).strip() or None) if m else None


def status_for_stage(stage: int, *, editing: bool) -> Status | None:
    if stage == 1:
        return "researching"
    if stage in (3, 4, 5):
        if editing:
            return "editing"
        return "writing" if stage == 3 else "validating"
    return None


def fields_from_update(update: Any) -> dict[str, Any]:
    if not isinstance(update, dict):
        return {}
    out: dict[str, Any] = {}
    if "user_topic" in update:
        out["topic"] = update["user_topic"]
        if update["user_topic"]:
            out["title"] = update["user_topic"]
    if "article_plan" in update:
        out["plan_md"] = update["article_plan"]
    if "final_article" in update:
        article = update["final_article"]
        out["article_md"] = article
        out["word_count"] = word_count(article)
        title = article_title(article)
        if title:
            out["title"] = title
    if "last_validator_feedback" in update:
        out["last_feedback_md"] = update["last_validator_feedback"]
    if "kept_validator_feedback" in update:
        out["kept_feedback_md"] = update["kept_validator_feedback"]
    if "research_round" in update:
        out["research_round"] = update["research_round"]
    return out


def fields_from_values(values: dict[str, Any]) -> dict[str, Any]:
    out = fields_from_update(values)
    docs = values.get("result_docs")
    if docs is not None:
        out["sources"] = [
            {"title": d["title"], "url": d["url"], "score": d["score"]} for d in docs
        ]
    return out
