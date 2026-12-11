"""Repository over the app tables (plain SQL on the shared pool)."""

from datetime import UTC, datetime
from typing import Any, get_args
from uuid import UUID

from psycopg import sql
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from blog_agent.db.models import (
    IN_PROGRESS,
    Article,
    ArticleSummary,
    ChatMessage,
    Counters,
    ModelUsage,
    Sort,
    StepUsage,
)
from blog_agent.llm.registry import ModelChoice
from blog_agent.llm.types import Role

_UPDATABLE = frozenset(
    {
        "title", "topic", "company", "author", "status", "stage", "research_round",
        "pending_interrupt", "failed_stage", "error", "progress_note", "plan_md",
        "article_md", "last_feedback_md", "kept_feedback_md", "word_count", "sources", "edit_round",
        "thinking_model", "fast_model", "completed_at",
    }
)  # fmt: skip
_JSONB = frozenset({"pending_interrupt", "sources"})
# Pipeline order of the model roles, for the per-step usage of an article.
_ROLE_ORDER = list(get_args(Role))
_LIVE = ("queued", "researching", "writing", "validating", "editing")
_ORDER = {
    "date_desc": "a.created_at DESC",
    "date_asc": "a.created_at ASC",
    "title_asc": "lower(a.title) ASC, a.created_at DESC",
    "title_desc": "lower(a.title) DESC, a.created_at DESC",
}
_TOTALS = """
LEFT JOIN LATERAL (
  SELECT COALESCE(sum(input_tokens), 0)::int AS input_tokens,
         COALESCE(sum(output_tokens), 0)::int AS output_tokens,
         COALESCE(sum(cost_usd), 0)::float8 AS cost_usd
  FROM llm_calls WHERE article_id = a.id
) t ON true
"""
_ARTICLE_SELECT = (
    f"SELECT a.*, t.input_tokens, t.output_tokens, t.cost_usd FROM articles a {_TOTALS}"
)


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


PING_TIMEOUT = 2.0


class Repo:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def create_article(
        self, topic: str, company: str, author: str, choice: ModelChoice
    ) -> Article:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "INSERT INTO articles (title, topic, company, author, status, stage,"
                " thinking_model, fast_model)"
                " VALUES (%s, %s, %s, %s, 'queued', 1, %s, %s) RETURNING id",
                (
                    topic,
                    topic,
                    company,
                    author,
                    choice.thinking_model,
                    choice.fast_model,
                ),
            )
            row = await cur.fetchone()
        article = await self.get_article(row["id"])
        assert article is not None
        return article

    async def get_article(self, id: UUID) -> Article | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(_ARTICLE_SELECT + " WHERE a.id = %s", (id,))
            row = await cur.fetchone()
        return Article(**row) if row else None

    async def update_article(self, id: UUID, **fields: Any) -> Article:
        bad = set(fields) - _UPDATABLE
        if bad:
            raise ValueError(f"Cannot update: {', '.join(sorted(bad))}")
        assignments = [
            sql.SQL("{} = %s").format(sql.Identifier(name)) for name in fields
        ] + [sql.SQL("updated_at = now()")]
        values = [
            Jsonb(v) if k in _JSONB and v is not None else v for k, v in fields.items()
        ]
        query = sql.SQL("UPDATE articles SET {} WHERE id = %s").format(
            sql.SQL(", ").join(assignments)
        )
        async with self._pool.connection() as conn:
            cur = await conn.execute(query, (*values, id))
            if cur.rowcount == 0:
                raise LookupError(f"No article {id}")
        article = await self.get_article(id)
        assert article is not None
        return article

    async def list_articles(self, q: str | None, sort: Sort) -> list[ArticleSummary]:
        where = ""
        params: list[Any] = []
        if q:
            where = (
                " WHERE (a.title ILIKE %s OR a.author ILIKE %s OR a.company ILIKE %s)"
            )
            pattern = f"%{_escape_like(q)}%"
            params = [pattern, pattern, pattern]
        query = (
            "SELECT a.id, a.title, a.company, a.author, a.status, a.stage, a.failed_stage,"
            " a.pending_interrupt->>'kind' AS pending_kind, a.word_count, t.cost_usd,"
            " a.created_at, a.updated_at, a.completed_at"
            f" FROM articles a {_TOTALS}{where} ORDER BY {_ORDER[sort]}"
        )
        async with self._pool.connection() as conn:
            cur = await conn.execute(query, params)
            rows = await cur.fetchall()
        return [ArticleSummary(**r) for r in rows]

    async def counters(self) -> Counters:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT count(*)::int AS total,"
                " (count(*) FILTER (WHERE status = ANY(%s)))::int AS in_progress"
                " FROM articles",
                (sorted(IN_PROGRESS),),
            )
            row = await cur.fetchone()
        return Counters(**row)

    async def add_message(
        self,
        article_id: UUID,
        role: str,
        text: str,
        *,
        author: str | None = None,
        options: list[dict] | None = None,
        chosen_option: str | None = None,
    ) -> ChatMessage:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "INSERT INTO chat_messages (article_id, role, author, text, options,"
                " chosen_option) VALUES (%s, %s, %s, %s, %s, %s) RETURNING *",
                (
                    article_id,
                    role,
                    author,
                    text,
                    Jsonb(options) if options is not None else None,
                    chosen_option,
                ),
            )
            row = await cur.fetchone()
        return ChatMessage(**row)

    async def messages(self, article_id: UUID) -> list[ChatMessage]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM chat_messages WHERE article_id = %s ORDER BY id",
                (article_id,),
            )
            rows = await cur.fetchall()
        return [ChatMessage(**r) for r in rows]

    async def load_settings_data(self) -> dict | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute("SELECT data FROM settings WHERE id = 1")
            row = await cur.fetchone()
        return row["data"] if row else None

    async def save_settings_data(self, data: dict) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO settings (id, data) VALUES (1, %s)"
                " ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data, updated_at = now()",
                (Jsonb(data),),
            )

    async def delete_settings_data(self) -> None:
        async with self._pool.connection() as conn:
            await conn.execute("DELETE FROM settings WHERE id = 1")

    async def fail_interrupted(self) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "UPDATE articles SET status = 'failed', failed_stage = stage,"
                " error = 'Interrupted by a server restart', pending_interrupt = NULL,"
                " updated_at = now() WHERE status = ANY(%s)",
                (list(_LIVE),),
            )
            return cur.rowcount

    async def ping(self) -> None:
        # A short wait: the pool's default (30 s) would hang the health check.
        async with self._pool.connection(timeout=PING_TIMEOUT) as conn:
            await conn.execute("SELECT 1")

    async def add_llm_call(
        self,
        article_id: UUID,
        role: str,
        model_id: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
    ) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO llm_calls (article_id, role, model_id, input_tokens,"
                " output_tokens, cost_usd) VALUES (%s, %s, %s, %s, %s, %s)",
                (article_id, role, model_id, input_tokens, output_tokens, cost_usd),
            )

    async def delete_article(self, id: UUID) -> bool:
        async with self._pool.connection() as conn:
            cur = await conn.execute("DELETE FROM articles WHERE id = %s", (id,))
            return cur.rowcount > 0

    async def usage_for_month(self, year: int, month: int) -> list[ModelUsage]:
        """Calls in the calendar month (UTC), half-open, whatever the session TimeZone."""
        lower = datetime(year, month, 1, tzinfo=UTC)
        upper = (
            datetime(year + 1, 1, 1, tzinfo=UTC)
            if month == 12
            else datetime(year, month + 1, 1, tzinfo=UTC)
        )
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT model_id, count(*)::int AS calls,"
                " COALESCE(sum(input_tokens), 0)::int AS input_tokens,"
                " COALESCE(sum(output_tokens), 0)::int AS output_tokens,"
                " COALESCE(sum(cost_usd), 0)::float8 AS cost_usd"
                " FROM llm_calls WHERE created_at >= %s AND created_at < %s"
                " GROUP BY model_id ORDER BY cost_usd DESC, model_id",
                (lower, upper),
            )
            rows = await cur.fetchall()
        return [ModelUsage(**r) for r in rows]

    async def usage_for_article(self, article_id: UUID) -> list[StepUsage]:
        """The article's calls grouped by role and model, in pipeline order."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT role, model_id, count(*)::int AS calls,"
                " COALESCE(sum(input_tokens), 0)::int AS input_tokens,"
                " COALESCE(sum(output_tokens), 0)::int AS output_tokens,"
                " COALESCE(sum(cost_usd), 0)::float8 AS cost_usd"
                " FROM llm_calls WHERE article_id = %s"
                " GROUP BY role, model_id"
                " ORDER BY COALESCE(array_position(%s::text[], role), 999), role,"
                " model_id",
                (article_id, _ROLE_ORDER),
            )
            rows = await cur.fetchall()
        return [StepUsage(**r) for r in rows]
