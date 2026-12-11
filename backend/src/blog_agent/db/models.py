"""Pydantic models for the app tables."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from blog_agent.graph.state import Option, PendingQuestion, Source

Status = Literal[
    "queued",
    "researching",
    "needs_input",
    "writing",
    "validating",
    "completed",
    "editing",
    "failed",
    "cancelled",
]
IN_PROGRESS: frozenset[Status] = frozenset(
    {"queued", "researching", "needs_input", "writing", "validating", "editing"}
)
Sort = Literal["date_desc", "date_asc", "title_asc", "title_desc"]


class Article(BaseModel):
    id: UUID
    title: str
    topic: str
    company: str
    author: str
    status: Status
    stage: int
    research_round: int
    pending_interrupt: PendingQuestion | None
    failed_stage: int | None
    error: str | None
    progress_note: str
    plan_md: str
    article_md: str
    last_feedback_md: str
    kept_feedback_md: str
    word_count: int
    sources: list[Source]
    edit_round: int
    thinking_model: str
    fast_model: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    # read-only totals from llm_calls
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class ArticleSummary(BaseModel):
    id: UUID
    title: str
    company: str
    author: str
    status: Status
    stage: int
    failed_stage: int | None
    pending_kind: str | None
    word_count: int
    cost_usd: float
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class ModelUsage(BaseModel):
    model_id: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class StepUsage(BaseModel):
    """One article's model calls for one role (step) on one model."""

    role: str
    model_id: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class ChatMessage(BaseModel):
    id: int
    article_id: UUID
    role: Literal["agent", "user", "system"]
    author: str | None
    text: str
    options: list[Option] | None
    chosen_option: str | None
    created_at: datetime


class Counters(BaseModel):
    total: int
    in_progress: int
