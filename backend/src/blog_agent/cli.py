"""Terminal CLI: run or resume one article in the terminal.

    blog-agent run --topic TEXT --company NAME [--thread ID] [--thinking-model ID] [--fast-model ID]
    blog-agent resume --thread ID [--thinking-model ID] [--fast-model ID]

Each article is one LangGraph thread in Postgres, so a stopped run resumes where it was.
"""

import argparse
import asyncio
import sys
import traceback
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, StateSnapshot
from pydantic import ValidationError

from blog_agent.config import REPO_ROOT, EnvSettings, load_env_file, load_settings
from blog_agent.factory import build_context
from blog_agent.graph.build import build_graph
from blog_agent.graph.context import RunContext, RunParams
from blog_agent.graph.hitl import NO_REPLY, HumanReply, RunCancelled
from blog_agent.graph.state import Option, PendingQuestion
from blog_agent.llm.registry import (
    ModelChoice,
    RegistryError,
    default_choice,
    load_models,
)
from blog_agent.persistence import open_checkpointer
from blog_agent.runs.stages import STAGES, stage_for_node, stage_for_question

ARTICLES_DIR = REPO_ROOT / "articles"

ANSWER_PROMPT = "Your answer (number or text): "
FEEDBACK_PROMPT = "Feedback (empty line to finish): "

Ask = Callable[[str], str]
Out = Callable[[str], None]

_ASK_FIRST = object()  # resume at a pending question: ask before running anything

# Progress events arrive while their node is still running, before its update does.
_EVENT_STAGE = {"sources_found": 1, "research_round": 1, "validator_cycle": 4}


def resume_hint(thread_id: str) -> str:
    return f"uv run blog-agent resume --thread {thread_id}"


def parse_answer(line: str, options: list[Option]) -> HumanReply:
    """A number picks that option; anything else is sent as text."""
    text = line.strip()
    if text.isdecimal() and 1 <= int(text) <= len(options):
        return {"option": options[int(text) - 1]["id"]}
    return {"text": text}


@dataclass
class _StageTracker:
    out: Out
    stage: int | None = None

    def enter(self, stage: int | None) -> None:
        if stage is None or stage == self.stage:
            return
        self.stage = stage
        self.out(f"[stage {stage}/{len(STAGES)}] {STAGES[stage - 1]}")


def _snapshot_stage(snapshot: StateSnapshot) -> int | None:
    """The stage of the node due to run next, looking inside subgraphs first."""
    for task in snapshot.tasks:
        if isinstance(task.state, StateSnapshot):
            inner = _snapshot_stage(task.state)
            if inner is not None:
                return inner
        stage = stage_for_node(task.name)
        if stage is not None:
            return stage
    return None


def _has_failed_task(snapshot: StateSnapshot) -> bool:
    """Whether a task, in this graph or a subgraph, stopped with an error."""
    return any(
        task.error is not None
        or (isinstance(task.state, StateSnapshot) and _has_failed_task(task.state))
        for task in snapshot.tasks
    )


def _event_line(event: dict) -> str:
    match event.get("kind"):
        case "sources_found":
            n = event["count"]
            return (
                f"  Found {n} source{'' if n == 1 else 's'} "
                f"({event['tavily_fallbacks']} from search-result text)."
            )
        case "research_round":
            return f"  Researching, round {event['round']}."
        case "llm_retry":
            return (
                f"  The {event['role']} model gave no usable output "
                f"({event['reason']}); retrying without thinking."
            )
        case "validator_cycle":
            return f"  Reviewer pass {event['cycle']} of up to {event['of']}."
    return f"  {event}"


def _section(out: Out, title: str, body: str) -> None:
    out(f"--- {title} ---")
    out(body)
    out("---")


def _render(q: PendingQuestion, values: dict, out: Out) -> None:
    d = q.get("details") or {}
    out("")
    match q["kind"]:
        case "plan_approval":
            _section(
                out,
                f"Plan (draft {d.get('draft')}, {d.get('sources')} sources, "
                f"target {d.get('word_target')} words)",
                d.get("plan", ""),
            )
        case "no_relevant_results":
            out(f"Best results (cutoff {d.get('cutoff')}):")
            for b in d.get("best", []):
                score = b.get("score")
                shown = f"{score:.2f}" if isinstance(score, int | float) else "----"
                out(f"  {shown}  {b.get('title', '')}  {b.get('url', '')}")
        case "all_walled":
            out("Walled or empty pages:")
            for url in d.get("urls", []):
                out(f"  {url}")
        case "max_cycles":
            out("Open questions:")
            for item in d.get("questions", []):
                out(f"  - {item}")
        case "validator_empty":
            _section(out, "Draft", d.get("draft", ""))
            if d.get("feedback"):
                _section(out, "Reviewer feedback so far", d["feedback"])
        case "finished":
            _section(out, "Finished article", values.get("final_article", ""))
            if d.get("reached_max_feedbacks") and d.get("last_validator_feedback"):
                _section(
                    out,
                    "Last reviewer feedback (review limit reached)",
                    d["last_validator_feedback"],
                )
    out(q["message"])
    for i, option in enumerate(q["options"], 1):
        out(f"  {i}. {option['label']}")


def _read_reply(q: PendingQuestion, ask: Ask) -> HumanReply | None:
    """One answer from the terminal; None means "exit" (an empty line when finished)."""
    finished = q["kind"] == "finished"
    while not (line := ask(FEEDBACK_PROMPT if finished else ANSWER_PROMPT).strip()):
        if finished:
            return None
    reply = parse_answer(line, q["options"])
    picked = next((o for o in q["options"] if o["id"] == reply.get("option")), None)
    if picked is not None and picked.get("needs_text"):
        while not (text := ask(f"{picked['label']}: ").strip()):
            pass
        reply["text"] = text
    return reply


def _save_article(articles_dir: Path, thread_id: str, article: str) -> Path:
    articles_dir.mkdir(parents=True, exist_ok=True)
    path = articles_dir / f"{thread_id}.md"
    path.write_text(article, encoding="utf-8")
    return path


async def _stream(
    graph: CompiledStateGraph,
    ctx: RunContext,
    cfg: dict,
    graph_input: Any,
    tracker: _StageTracker,
    out: Out,
) -> None:
    async for _ns, mode, chunk in graph.astream(
        graph_input,
        cfg,
        context=ctx,
        stream_mode=["updates", "custom"],
        subgraphs=True,
    ):
        if mode == "custom":
            tracker.enter(_EVENT_STAGE.get(chunk.get("kind")))
            out(_event_line(chunk))
        else:
            for node in chunk:
                tracker.enter(stage_for_node(node))


async def drive(
    graph: CompiledStateGraph,
    ctx: RunContext,
    thread_id: str,
    first_input: dict | None,
    *,
    ask: Ask = input,
    out: Out = print,
    articles_dir: Path = ARTICLES_DIR,
) -> int:
    """Run (first_input) or resume (None) the thread in the terminal; return the exit code."""
    cfg = {"configurable": {"thread_id": thread_id}}
    hint = resume_hint(thread_id)
    tracker = _StageTracker(out)
    out(f"Thread {thread_id}. Resume with: {hint}")

    snapshot = await graph.aget_state(cfg, subgraphs=True)
    started = bool(snapshot.values or snapshot.next)
    graph_input: Any = first_input
    if first_input is not None and started:
        out(f"Thread {thread_id} already has a run. {hint}")
        return 1
    if first_input is None:
        if not started:
            out(f"No run found for thread {thread_id}.")
            return 1
        if snapshot.interrupts and not _has_failed_task(snapshot):
            graph_input = _ASK_FIRST
        else:  # stopped or failed mid-run: continue from the last checkpoint
            # A gate that failed after its reply replays that reply; NO_REPLY only
            # replaces the reply stored for the run, so no later question takes it.
            graph_input = Command(resume=NO_REPLY)
            tracker.enter(_snapshot_stage(snapshot))

    while True:
        if graph_input is not _ASK_FIRST:
            try:
                await _stream(graph, ctx, cfg, graph_input, tracker, out)
            except RunCancelled:
                out("Cancelled.")
                return 0
            except Exception as exc:  # noqa: BLE001 - any failure: report, offer resume
                traceback.print_exception(exc, file=sys.stderr)
                failed = await graph.aget_state(cfg, subgraphs=True)
                stage = _snapshot_stage(failed) or tracker.stage or 1
                out(f"Failed at stage {stage}: {str(exc) or type(exc).__name__}")
                out(f"Resume with: {hint}")
                return 1
            snapshot = await graph.aget_state(cfg, subgraphs=True)

        if not snapshot.interrupts:
            out("The run ended.")
            return 0
        q: PendingQuestion = snapshot.interrupts[0].value
        tracker.enter(stage_for_question(q))
        if q["kind"] == "finished":
            path = _save_article(
                articles_dir, thread_id, snapshot.values.get("final_article", "")
            )
        _render(q, snapshot.values, out)
        try:
            reply = _read_reply(q, ask)
        except (EOFError, KeyboardInterrupt):
            out("")
            out(f"Stopped. Resume with: {hint}")
            return 130
        if reply is None:
            out(f"Article saved to {path}")
            return 0
        graph_input = Command(resume=reply)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blog-agent", description=__doc__.splitlines()[0]
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="start a new article")
    run.add_argument("--topic", required=True)
    run.add_argument("--company", required=True)
    run.add_argument("--thread", help="thread id (default: a new one)")

    resume = sub.add_parser(
        "resume", help="continue an article from its last checkpoint"
    )
    resume.add_argument("--thread", required=True)

    for p in (run, resume):
        p.add_argument(
            "--thinking-model", help="model id (default: first local thinking model)"
        )
        p.add_argument(
            "--fast-model", help="model id (default: first local fast model)"
        )
    return parser


def _config_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):  # never echo the input: it holds secrets
        return "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}"
            for e in exc.errors(include_input=False, include_url=False)
        )
    return str(exc)


def _context(settings: EnvSettings, args: argparse.Namespace) -> RunContext:
    thinking, fast = args.thinking_model, args.fast_model
    if not (thinking and fast):
        default = default_choice(load_models(settings.models_file))
        thinking = thinking or default.thinking_model
        fast = fast or default.fast_model
    return build_context(settings, RunParams(), ModelChoice(thinking, fast))


async def _run(
    settings: EnvSettings, ctx: RunContext, thread_id: str, first_input
) -> int:
    async with AsyncExitStack() as stack:
        try:
            saver = await stack.enter_async_context(
                open_checkpointer(settings.database_url)
            )
        except Exception as exc:  # noqa: BLE001 - never echo the URL: it holds secrets
            print(f"Cannot reach the database: {type(exc).__name__}", file=sys.stderr)
            return 1
        return await drive(build_graph(saver), ctx, thread_id, first_input)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    load_env_file()
    try:
        settings = load_settings()
        ctx = _context(settings, args)
    except (ValidationError, RegistryError) as exc:
        print(f"Configuration error: {_config_error(exc)}", file=sys.stderr)
        return 2

    if args.command == "run":
        thread_id = args.thread or uuid4().hex
        first_input = {"user_topic": args.topic, "company": args.company}
    else:
        thread_id, first_input = args.thread, None
    try:
        return asyncio.run(_run(settings, ctx, thread_id, first_input))
    except KeyboardInterrupt:
        print(f"\nStopped. Resume with: {resume_hint(thread_id)}")
        return 130
