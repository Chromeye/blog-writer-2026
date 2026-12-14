"""Run manager: one asyncio task per running article.

A run streams the graph and copies what the UI needs into the article's row, the chat
and the event bus. HTTP handlers call the manager and return; they never run the graph.
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import partial
from typing import Any
from uuid import UUID

from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, StateSnapshot

from blog_agent.db.models import Article, ChatMessage, Status
from blog_agent.db.repo import Repo
from blog_agent.graph.context import RunContext, RunParams
from blog_agent.graph.hitl import (
    APPROVE,
    CANCEL,
    FINISH,
    NO_REPLY,
    WRITE_ANYWAY,
    HumanReply,
    RunCancelled,
    current_question,
)
from blog_agent.llm.registry import ModelChoice, ModelEntry, RegistryError, call_cost
from blog_agent.llm.types import LLMOutputError, Usage
from blog_agent.runs.budget import paid_call_refusal
from blog_agent.runs.events import EventBus
from blog_agent.runs.revert import finished_checkpoint
from blog_agent.runs.settings import run_params, settings_from_data
from blog_agent.runs.stages import (
    EVENT_STAGE,
    STAGES,
    has_failed_task,
    merged_values,
    progress_text,
    snapshot_stage,
    stage_for_node,
    stage_for_question,
)
from blog_agent.runs.sync import (
    fields_from_update,
    fields_from_values,
    status_for_stage,
)

log = logging.getLogger(__name__)

ContextFactory = Callable[[RunParams, ModelChoice], RunContext]

NO_RESULT = "The run ended without a result"
INTERRUPTED = "Interrupted by a server restart"
CANCELLED = "Cancelled."
KEPT_PREVIOUS = "Kept the previous version."
NOT_PUT_BACK = (
    "The edit pass was stopped, but the finished version could not be put back. "
    "Use Keep previous version."
)
MAX_REPLY_CHARS = 10_000


class Conflict(Exception):
    """The request doesn't fit the article's state (the API turns it into 409)."""


class BudgetRefused(ValueError):
    """A queued run reached its slot after the monthly cap: it fails with this text."""


class BadReply(ValueError):
    """The payload doesn't fit the pending question (the API turns it into 422)."""


@dataclass
class _Run:
    id: UUID
    article: Article | None = None  # the row as last written or read by this run
    # Set once the run ends normally (needs_input or completed): its last writes.
    settle: "asyncio.Future[None] | None" = None


def _config(article_id: UUID) -> dict:
    return {"configurable": {"thread_id": str(article_id)}}


def _stage_fields(article: Article, stage: int) -> dict[str, Any]:
    fields: dict[str, Any] = {"stage": stage}
    status = status_for_stage(stage, editing=article.edit_round > 0)
    if status is not None:
        fields["status"] = status
    return fields


def stage_after_reply(
    q: dict, option: str | None, *, editing: bool
) -> tuple[int | None, Status]:
    """The stage (None: unchanged) and status to show once a question is answered.

    The graph only reports a stage when a node finishes, and `write_check` can take
    minutes, so approving the plan has to move the row to "writing" right away.
    """
    kind = q.get("kind")
    if kind == "plan_approval":
        if option == APPROVE:
            return 3, status_for_stage(3, editing=editing) or "writing"
        return 1, "researching"  # feedback: the plan is regenerated
    if kind == "max_cycles" and option == WRITE_ANYWAY:
        return 3, status_for_stage(3, editing=editing) or "writing"
    status = status_for_stage(stage_for_question(q), editing=editing)
    return None, status or "researching"


def _check_reply(
    q: dict, reply: HumanReply
) -> tuple[str | None, str | None, str | None]:
    """Validate a reply against the pending question: (option, text, option's label).

    `text` is stripped, None when empty. Raises BadReply.
    """
    option = reply.get("option") or None
    raw = reply.get("text") or ""
    if len(raw) > MAX_REPLY_CHARS:
        raise BadReply(f"The reply is over {MAX_REPLY_CHARS} characters")
    text = raw.strip() or None
    if option is None and text is None:
        raise BadReply("The reply has no option and no text")
    label = None
    if option is not None:
        offered = {o["id"]: o for o in q.get("options") or []}
        picked = offered.get(option)
        if picked is None:
            raise BadReply(f"{option!r} is not an option here")
        if picked.get("needs_text") and text is None:
            raise BadReply(f"{picked['label']!r} needs text")
        label = picked["label"]
    return option, text, label


# Errors the code raises on purpose, with messages written for people. Anything else
# (a database or network error, say) can carry hosts and ports: it only goes to the log.
_DOMAIN_ERRORS = (RegistryError, LLMOutputError, ValueError)


def _user_error(exc: Exception) -> str:
    if isinstance(exc, _DOMAIN_ERRORS):
        return str(exc) or type(exc).__name__
    return f"Unexpected error ({type(exc).__name__}). See the server log."


def _check_cancellable(article: Article) -> None:
    if article.status == "cancelled":
        raise Conflict("The article is already cancelled")
    if article.completed_at is not None:
        raise Conflict("A completed article cannot be cancelled")


def _check_revertable(article: Article) -> None:
    if article.completed_at is None:
        raise Conflict("Nothing to revert: the article has not finished yet")
    if article.status == "completed":
        raise Conflict("The article is already at its last finished version")
    if article.status == "cancelled":
        raise Conflict("The article is already cancelled")


class _Unusable:
    """Stands in for a service a revert must not use: any attribute access fails."""

    def __init__(self, name: str) -> None:
        self._name = name

    def __getattr__(self, attr: str) -> Any:
        raise AssertionError(f"a revert must not use {self._name}")


def _inert_context(params: RunParams) -> RunContext:
    """The context of a revert: it calls no model, search, fetcher or tone library."""
    return RunContext(
        params=params,
        llm=_Unusable("llm"),  # type: ignore[arg-type]
        search=_Unusable("search"),  # type: ignore[arg-type]
        fetcher=_Unusable("fetcher"),  # type: ignore[arg-type]
        tone=_Unusable("tone"),  # type: ignore[arg-type]
        today=date.today(),
    )


class RunManager:
    def __init__(
        self,
        graph: CompiledStateGraph,
        repo: Repo,
        bus: EventBus,
        context_for: ContextFactory,
        models: dict[str, ModelEntry],
        max_concurrent: int,
        *,
        spend_cap: float | None = None,
    ) -> None:
        self._graph = graph
        self._spend_cap = spend_cap
        self._repo = repo
        self._bus = bus
        self._context_for = context_for
        self._models = models
        self._slots = asyncio.Semaphore(max_concurrent)
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
        # Articles a request is working on; reserved before the request's first await.
        self._busy: set[UUID] = set()
        # Why a task was cancelled. Neither: the server is stopping.
        self._deleting: set[UUID] = set()
        self._cancelling: set[UUID] = set()
        self._reverting: set[UUID] = set()

    # --- public ----------------------------------------------------------------------

    @property
    def spend_cap(self) -> float | None:
        """Monthly cap in USD for paid models (`MONTHLY_SPEND_CAP_USD`); None = none."""
        return self._spend_cap

    async def _check_budget_for_run(self, article: Article) -> None:
        """As `_check_budget`, for a queued run: the run fails with the message."""
        try:
            await self._check_budget(article)
        except Conflict as exc:
            raise BudgetRefused(str(exc)) from None

    async def _check_budget(self, article: Article) -> None:
        """Refuse (409) a call that would resume a paid article past the monthly cap."""
        refusal = await paid_call_refusal(
            self._repo,
            self._models,
            self._spend_cap,
            (article.thinking_model, article.fast_model),
        )
        if refusal is not None:
            raise Conflict(refusal)

    async def start(self, article_id: UUID) -> None:
        """Schedule the article's first run (from its topic)."""
        if self.is_running(article_id):
            raise Conflict("The article is already running")
        self._reserve(article_id)
        try:
            article = await self._repo.get_article(article_id)
            if article is None:
                raise KeyError(article_id)
            self._schedule(
                article_id, {"user_topic": article.topic, "company": article.company}
            )
        finally:
            self._busy.discard(article_id)

    async def cancel(self, article_id: UUID) -> Article:
        self._reserve(article_id)
        # Taken before the first await: while reserved no new task can start, so if
        # there is none now, nothing else writes the row until we are done.
        task = self._tasks.get(article_id)
        try:
            article = await self._repo.get_article(article_id)
            if article is None:
                raise KeyError(article_id)
            _check_cancellable(article)
            if task is not None:
                self._cancelling.add(article_id)
                # If shutdown already cancelled the task (`task.cancelling()`), this
                # second cancel could cut its bookkeeping short. Near-unreachable:
                # uvicorn stops taking requests before the lifespan calls shutdown().
                task.cancel()
                await asyncio.wait({task})
                article = await self._repo.get_article(article_id)
                if article is None:
                    raise KeyError(article_id)
                if article.status == "cancelled":
                    return article
                # The run ended before the cancel reached it (or never started).
                _check_cancellable(article)
            return await self._mark_cancelled(article_id)
        finally:
            self._release(article_id, task)

    async def delete(self, article_id: UUID) -> None:
        """Stop the article's run if any, then remove its thread, row and chat."""
        self._reserve(article_id)
        task = self._tasks.get(article_id)
        try:
            if await self._repo.get_article(article_id) is None:
                raise KeyError(article_id)
            if task is not None:
                self._deleting.add(article_id)
                # As in cancel(): a task shutdown already cancelled could have its
                # bookkeeping cut short here; near-unreachable once uvicorn is stopping.
                task.cancel()
                await asyncio.wait({task})
            await self._graph.checkpointer.adelete_thread(str(article_id))
            await self._repo.delete_article(article_id)
            self._bus.publish(article_id, "deleted", {})
        finally:
            self._release(article_id, task)

    async def reply(self, article_id: UUID, reply: HumanReply) -> Article:
        """Answer the pending question and resume the run.

        On a completed article this starts an edit pass (stage 6 feedback).
        """
        self._reserve(article_id)
        try:
            if self.is_running(article_id):
                raise Conflict("The article is already running")
            article = await self._repo.get_article(article_id)
            if article is None:
                raise KeyError(article_id)
            q = article.pending_interrupt
            if q is None or article.status not in ("needs_input", "completed"):
                raise Conflict("The article is not waiting for a reply")
            option, text, label = _check_reply(q, reply)
            if option == CANCEL and article.completed_at is not None:
                raise BadReply(
                    "A finished article cannot be cancelled; use Keep previous version"
                )
            if option not in (CANCEL, FINISH):  # neither calls a model
                await self._check_budget(article)
            await self._say(
                article_id,
                "user",
                text or label or "",
                author=reply.get("author"),
                chosen_option=option,
            )
            fields: dict[str, Any] = {"pending_interrupt": None}
            if article.status == "completed":
                fields.update(
                    edit_round=article.edit_round + 1, status="editing", stage=4
                )
            else:
                stage, status = stage_after_reply(
                    q, option, editing=article.edit_round > 0
                )
                fields["status"] = status
                if stage is not None:
                    fields["stage"] = stage
            article = await self._update(article_id, **fields)
            self._schedule(article_id, Command(resume=dict(reply)))
            return article
        finally:
            self._busy.discard(article_id)

    async def retry(self, article_id: UUID) -> Article:
        """Carry a failed run on from its last checkpoint (or start it, if none)."""
        self._reserve(article_id)
        try:
            if self.is_running(article_id):
                raise Conflict("The article is already running")
            article = await self._repo.get_article(article_id)
            if article is None:
                raise KeyError(article_id)
            if article.status != "failed":
                raise Conflict("Only a failed article can be retried")
            await self._check_budget(article)
            snap = await self._graph.aget_state(_config(article_id))
            graph_input: Any
            if not snap.values and not snap.next:
                # Never ran (e.g. queued when the server stopped): start from the topic.
                graph_input = {"user_topic": article.topic, "company": article.company}
            else:
                graph_input = Command(resume=NO_REPLY)
            article = await self._update(
                article_id, status="queued", error=None, failed_stage=None
            )
            self._schedule(article_id, graph_input)
            return article
        finally:
            self._busy.discard(article_id)

    async def revert(self, article_id: UUID) -> Article:
        """Put an article back to its last finished version (keep previous version).

        Stops a running edit pass first. The run this schedules makes no model call:
        it re-asks the `finished` question from the newest checkpoint that asked it.
        """
        self._reserve(article_id)
        # Taken before the first await, as in cancel().
        task = self._tasks.get(article_id)
        try:
            article = await self._repo.get_article(article_id)
            if article is None:
                raise KeyError(article_id)
            _check_revertable(article)
            if task is not None:
                # The cancelled run writes nothing (`_on_task_cancelled`).
                self._reverting.add(article_id)
                task.cancel()
                await asyncio.wait({task})
                # At once: a later stop of the revert's own run must still fail it.
                self._reverting.discard(article_id)
                article = await self._repo.get_article(article_id)
                if article is None:
                    raise KeyError(article_id)
                # The pass may have finished before the cancel reached it.
                _check_revertable(article)
            config = await finished_checkpoint(self._graph, article_id)
            if config is None:
                raise Conflict("There is no finished version to go back to")
            article = await self._update(
                article_id,
                status="queued",
                pending_interrupt=None,
                error=None,
                failed_stage=None,
                progress_note="",
            )
            await self._say(article_id, "system", KEPT_PREVIOUS)
            self._schedule(article_id, None, config)
            return article
        finally:
            self._release(article_id, task)

    async def recover(self) -> int:
        """At startup: no run is live, so fail the rows that say otherwise."""
        return await self._repo.fail_interrupted()

    def is_running(self, article_id: UUID) -> bool:
        task = self._tasks.get(article_id)
        return task is not None and not task.done()

    async def wait(self, article_id: UUID) -> None:
        """Wait for the article's task to end, if it has one (tests and shutdown)."""
        task = self._tasks.get(article_id)
        if task is not None:
            await asyncio.wait({task})

    async def shutdown(self) -> None:
        """Cancel every run (they end `failed`, "Interrupted by a server restart")."""
        tasks = [t for t in self._tasks.values() if not t.done()]
        for task in tasks:
            # A task already being cancelled (user cancel, delete) is left alone: a
            # second cancel would interrupt its bookkeeping.
            if not task.cancelling():
                task.cancel()
        if tasks:
            await asyncio.wait(tasks)

    # --- tasks -----------------------------------------------------------------------

    def _reserve(self, article_id: UUID) -> None:
        if article_id in self._busy:
            raise Conflict("Another request is working on this article")
        self._busy.add(article_id)

    def _release(self, article_id: UUID, task: asyncio.Task[None] | None) -> None:
        self._busy.discard(article_id)
        # If the caller was itself cancelled while waiting, the task may still be
        # ending; it clears these itself when done (`_forget`).
        if task is None or task.done():
            self._cancelling.discard(article_id)
            self._deleting.discard(article_id)
            self._reverting.discard(article_id)

    def _schedule(
        self, article_id: UUID, graph_input: Any, config: dict | None = None
    ) -> None:
        """Start a run. `config` (a checkpoint's) is only given by a revert."""
        if self.is_running(article_id):
            raise Conflict("The article is already running")
        task = asyncio.create_task(
            self._run(article_id, graph_input, config),
            name=f"article-run-{article_id}",
        )
        self._tasks[article_id] = task
        # A callback, not a `finally` in `_run`: it also runs for a task cancelled
        # before it started, and it runs before any `wait()` caller resumes.
        task.add_done_callback(partial(self._forget, article_id))

    def _forget(self, article_id: UUID, task: asyncio.Task[None]) -> None:
        if self._tasks.get(article_id) is task:
            del self._tasks[article_id]
        if article_id not in self._busy:
            self._cancelling.discard(article_id)
            self._deleting.discard(article_id)
            self._reverting.discard(article_id)

    async def _run(
        self, article_id: UUID, graph_input: Any, config: dict | None = None
    ) -> None:
        """The body of each task. Never raises, except CancelledError."""
        run = _Run(article_id)
        try:
            try:
                await self._drive(run, graph_input, config)
            except RunCancelled:
                if run.article is None or run.article.completed_at is None:
                    raise
                # Free text routed to Cancel during an edit pass: a finished article
                # is never cancelled, it goes back to its finished version.
                await self._put_back(run)
        except asyncio.CancelledError:
            # Plain awaits: nothing calls cancel() twice on a task (requests reserve
            # the article; shutdown skips tasks already being cancelled).
            await self._record_end(run, self._on_task_cancelled(run))
            raise
        except RunCancelled:  # the human picked Cancel at a gate
            await self._record_end(run, self._mark_cancelled(article_id))
        except Exception as exc:
            log.exception("The run for article %s failed", article_id)
            await self._record_end(run, self._fail(run, _user_error(exc)))

    async def _record_end(self, run: _Run, bookkeeping: Any) -> None:
        try:
            await bookkeeping
        except Exception:
            log.exception("Could not record how the run for article %s ended", run.id)

    async def _on_task_cancelled(self, run: _Run) -> None:
        if run.settle is not None:
            # The run had already ended normally. Let its last writes finish so the
            # row is whole, and write nothing else: a cancel then sees the settled
            # row (and refuses a completed one), shutdown leaves it as it is, and a
            # delete only goes ahead once these writes are done.
            await asyncio.shield(run.settle)
            return
        if run.id in self._deleting:
            return  # the row is about to go: write nothing
        if run.id in self._reverting:
            return  # the revert writes the row next: write nothing
        if run.id in self._cancelling:
            await self._mark_cancelled(run.id)
        else:
            await self._fail(run, INTERRUPTED)

    async def _drive(
        self, run: _Run, graph_input: Any, config: dict | None = None
    ) -> None:
        run.article = await self._repo.get_article(run.id)
        if run.article is None:
            return
        if config is not None:  # a revert; its graph input is always None
            await self._revert_run(run, config)
            return
        if self._slots.locked():
            # Always written (and published), even if the row already reads queued,
            # so a watcher sees the run waiting for a slot.
            run.article = await self._update(run.id, status="queued")
        async with self._slots:
            if run.article.status == "queued":
                # The wait list is unbounded: a burst accepted below the cap is
                # re-checked here, so it can't all run once the cap is passed.
                await self._check_budget_for_run(run.article)
                stage_status = status_for_stage(
                    run.article.stage, editing=run.article.edit_round > 0
                )
                await self._write(run, {"status": stage_status or "researching"})
            data = await self._repo.load_settings_data()
            params = run_params(settings_from_data(data, self._models))
            choice = ModelChoice(run.article.thinking_model, run.article.fast_model)
            ctx = self._context_for(params, choice)
            await self._stream(run, ctx, graph_input)
            await self._settle(run)

    async def _revert_run(
        self, run: _Run, config: dict, error: str = NO_RESULT
    ) -> None:
        """Re-ask `finished` from the checkpoint `config` names (see runs/revert.py).

        It calls no model: it takes no slot, and needs neither settings nor the
        article's models, so it works after a model was removed. `error` is the
        failure text if it ends without the question.
        """
        await self._stream(run, _inert_context(RunParams()), None, config)
        await self._settle(run, error)

    async def _put_back(self, run: _Run) -> None:
        """After a Cancel at a gate of an edit pass: back to the finished version.

        Ends `failed` (never `cancelled`) if that version can't be put back.
        """
        try:
            config = await finished_checkpoint(self._graph, run.id)
            if config is None:
                log.error("Article %s has no finished checkpoint to put back", run.id)
                await self._fail(run, NOT_PUT_BACK)
                return
            await self._say(run.id, "system", KEPT_PREVIOUS)
            await self._revert_run(run, config, NOT_PUT_BACK)
        except Exception:
            log.exception(
                "Could not put article %s back to its finished version", run.id
            )
            await self._record_end(run, self._fail(run, NOT_PUT_BACK))

    async def _stream(
        self,
        run: _Run,
        ctx: RunContext,
        graph_input: Any,
        config: dict | None = None,
    ) -> None:
        if config is None:
            config = _config(run.id)
        if isinstance(graph_input, Command) and config["configurable"].get(
            "checkpoint_id"
        ):
            # LangGraph would replay the reply stored there and drop this one.
            raise RuntimeError("Never resume a command from a checkpoint id")
        async for _ns, mode, chunk in self._graph.astream(
            graph_input,
            config,
            context=ctx,
            stream_mode=["updates", "custom"],
            subgraphs=True,
        ):
            if mode == "custom":
                await self._on_event(run, chunk)
            elif isinstance(chunk, dict):
                for node, update in chunk.items():
                    if node == "__interrupt__":
                        continue
                    fields = fields_from_update(update)
                    stage = stage_for_node(node)
                    if stage is not None:
                        fields.update(_stage_fields(run.article, stage))
                    await self._write(run, fields)

    async def _on_event(self, run: _Run, event: Any) -> None:
        if not isinstance(event, dict):
            return
        kind = event.get("kind")
        if kind == "llm_usage":
            await self._record_usage(run, event)
            return
        text = progress_text(event)
        if text is None:
            return
        fields: dict[str, Any] = {"progress_note": text}
        stage = EVENT_STAGE.get(kind)
        if stage is not None:
            fields.update(_stage_fields(run.article, stage))
        await self._write(run, fields)
        self._bus.publish(run.id, "progress", {"text": text})

    async def _record_usage(self, run: _Run, event: dict) -> None:
        model = event["model"]
        usage = Usage(int(event["input_tokens"]), int(event["output_tokens"]))
        entry = self._models.get(model)
        cost = call_cost(entry, usage) if entry is not None else 0.0
        await self._repo.add_llm_call(
            run.id,
            event["role"],
            model,
            usage.input_tokens,
            usage.output_tokens,
            cost,
        )
        article = await self._repo.get_article(run.id)
        if article is not None:
            run.article = article
            self._publish(article)

    async def _settle(self, run: _Run, error: str = NO_RESULT) -> None:
        """After the stream: copy the final state; ask the human, or fail (`error`)."""
        snap = await self._graph.aget_state(_config(run.id), subgraphs=True)
        fields = fields_from_values(merged_values(snap))
        if not snap.interrupts or has_failed_task(snap):
            await self._write(run, fields)
            await self._fail(run, error, snap)
            return
        # A revert can land on a finished question saved before it had options.
        q = current_question(snap.interrupts[0].value)
        fields.update(
            pending_interrupt=q, stage=stage_for_question(q), progress_note=""
        )
        if q["kind"] == "finished":
            fields.update(status="completed", completed_at=datetime.now(UTC))
        else:
            fields["status"] = "needs_input"
        # Shielded: a cancel landing now must not leave a half-settled row (e.g.
        # completed without the agent message). `_on_task_cancelled` waits for it.
        run.settle = asyncio.ensure_future(self._settle_writes(run, fields, q))
        await asyncio.shield(run.settle)

    async def _settle_writes(self, run: _Run, fields: dict[str, Any], q: dict) -> None:
        await self._write(run, fields)
        await self._say(run.id, "agent", q["message"], options=q["options"])

    async def _fail(
        self, run: _Run, error: str, snap: StateSnapshot | None = None
    ) -> None:
        if run.article is None:
            run.article = await self._repo.get_article(run.id)
            if run.article is None:
                return
        stage = None
        try:
            if snap is None:
                snap = await self._graph.aget_state(_config(run.id), subgraphs=True)
            stage = snapshot_stage(snap)
        except Exception:
            log.exception("Could not read the state of article %s", run.id)
        stage = stage or run.article.stage
        await self._write(
            run,
            {
                "status": "failed",
                "failed_stage": stage,
                "error": error,
                "pending_interrupt": None,
                "progress_note": "",
            },
        )
        await self._say(run.id, "system", f"Failed at {STAGES[stage - 1]}: {error}")

    async def _mark_cancelled(self, article_id: UUID) -> Article:
        article = await self._update(
            article_id,
            status="cancelled",
            pending_interrupt=None,
            error=None,
            failed_stage=None,
        )
        await self._say(article_id, "system", CANCELLED)
        return article

    # --- writes: every article change and chat message goes through these -----------

    async def _write(self, run: _Run, fields: dict[str, Any]) -> None:
        """Update the run's article with the fields that differ from its last row."""
        assert run.article is not None
        changes = {k: v for k, v in fields.items() if getattr(run.article, k) != v}
        if changes:
            run.article = await self._update(run.id, **changes)

    async def _update(self, article_id: UUID, **fields: Any) -> Article:
        article = await self._repo.update_article(article_id, **fields)
        self._publish(article)
        return article

    def _publish(self, article: Article) -> None:
        self._bus.publish(article.id, "article", article.model_dump(mode="json"))

    async def _say(
        self, article_id: UUID, role: str, text: str, **kw: Any
    ) -> ChatMessage:
        message = await self._repo.add_message(article_id, role, text, **kw)
        self._bus.publish(article_id, "chat", message.model_dump(mode="json"))
        return message
