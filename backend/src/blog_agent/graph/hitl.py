"""Gate nodes: pause the graph for the human and route the reply to a handler."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TypedDict
from uuid import uuid4

from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from blog_agent.graph.context import RunContext
from blog_agent.graph.prompts import RoutedReply, router_prompt
from blog_agent.graph.state import ChatTurn, GateKind, Option, PendingQuestion
from blog_agent.llm.types import LLMCaller, LLMOutputError

log = logging.getLogger(__name__)

APPROVE = "approve"
CANCEL = "cancel"
CHANGE_TOPIC = "change_topic"
RETRY = "retry"
RETRY_NO_THINKING = "retry_no_thinking"
LOWER_CUTOFF = "lower_cutoff"
WRITE_ANYWAY = "write_anyway"
ONE_MORE_ROUND = "one_more_round"
OVERRIDE = "override"
FINISH = "finish"
FEEDBACK = "feedback"
AGENT_REVIEW = "agent_review"


class HumanReply(TypedDict, total=False):
    option: str | None
    text: str | None
    author: str | None


NO_REPLY: HumanReply = {"option": None, "text": None}
"""Resume value that answers nothing: the gate shows its question again, unchanged.

Used to continue a thread after a failure. Resuming with `None` instead would leave
the last reply stored at the root, and the next question would take it as its answer.
(Not `{}`: LangGraph reads an empty dict as an empty map of interrupt ids.)
"""


@dataclass(frozen=True)
class HumanChoice:
    option: str
    text: str | None


class RunCancelled(Exception):
    """The human cancelled the run."""


Handler = Callable[[dict, HumanChoice, RunContext], Command | None]
"""Maps a resolved choice to the next step; None means "ask again"."""

REASK_PREFIX = "I need a bit more: "


def _opt(
    id: str, label: str, *, primary: bool = False, needs_text: bool = False
) -> Option:
    o = Option(id=id, label=label)
    if primary:
        o["primary"] = True
    if needs_text:
        o["needs_text"] = True
    return o


# Labels and order from CLAUDE.md, "Recoverable failures" and the stage table.
PLAN_OPTIONS: list[Option] = [_opt(APPROVE, "Approve plan", primary=True)]
NO_QUERIES_OPTIONS: list[Option] = [
    _opt(CHANGE_TOPIC, "Change topic and retry", primary=True, needs_text=True),
    _opt(RETRY, "Retry"),
    _opt(CANCEL, "Cancel"),
]
NO_RELEVANT_OPTIONS: list[Option] = [
    _opt(CHANGE_TOPIC, "Change topic and retry", primary=True, needs_text=True),
    _opt(RETRY, "Retry"),
    _opt(LOWER_CUTOFF, "Lower the relevance cutoff and retry"),
    _opt(CANCEL, "Cancel"),
]
ALL_WALLED_OPTIONS: list[Option] = [
    _opt(CHANGE_TOPIC, "Change topic and retry", primary=True, needs_text=True),
    _opt(RETRY, "Retry"),
    _opt(CANCEL, "Cancel"),
]
MAX_CYCLES_OPTIONS: list[Option] = [
    _opt(WRITE_ANYWAY, "Write with what we have", primary=True),
    _opt(ONE_MORE_ROUND, "One more research round"),
    _opt(CHANGE_TOPIC, "Change topic", needs_text=True),
    _opt(CANCEL, "Cancel"),
]
EMPTY_OUTPUT_OPTIONS: list[Option] = [
    _opt(RETRY, "Retry", primary=True),
    _opt(RETRY_NO_THINKING, "Retry without thinking"),
    _opt(CANCEL, "Cancel"),
]
VALIDATOR_EMPTY_OPTIONS: list[Option] = [
    _opt(RETRY_NO_THINKING, "Retry without thinking", primary=True),
    _opt(OVERRIDE, "Override", needs_text=True),
    _opt(FINISH, "Finish the article as is"),
]
FINISHED_OPTIONS: list[Option] = [_opt(AGENT_REVIEW, "Review with the agent")]


def question(
    kind: GateKind,
    stage: int,
    message: str,
    options: list[Option],
    details: dict | None = None,
    retry_node: str | None = None,
) -> PendingQuestion:
    q = PendingQuestion(
        kind=kind,
        stage=stage,
        message=message,
        # Copies, so state never aliases the module-level option lists.
        options=[Option(**o) for o in options],
        details=dict(details or {}),
    )
    if retry_node is not None:
        q["retry_node"] = retry_node
    return q


def current_question(q: PendingQuestion) -> PendingQuestion:
    """The question with today's options: a `finished` question saved before
    2026-12-14 has none, so it gets the "Review with the agent" option."""
    if q["kind"] != "finished" or q["options"]:
        return q
    return {**q, "options": [Option(**o) for o in FINISHED_OPTIONS]}


def _clean(text: str | None) -> str | None:
    return (text or "").strip() or None


async def resolve_reply(
    reply: HumanReply, q: PendingQuestion, llm: LLMCaller
) -> HumanChoice | None:
    """Turn a button press or free text into one of the offered options (or feedback)."""
    q = current_question(q)
    ids = {o["id"] for o in q["options"]}
    text = _clean(reply.get("text"))
    option = reply.get("option")
    if option in ids:
        return HumanChoice(option, text)
    if text is None:
        return None
    if q["kind"] == "finished":
        # Typed text on a finished article is always feedback for one rewrite.
        return HumanChoice(FEEDBACK, text)
    if not ids:
        return HumanChoice(FEEDBACK, text)
    try:
        res = await llm.call(
            "router",
            router_prompt(q["message"], q["options"], text),
            schema=RoutedReply,
        )
    except LLMOutputError:
        log.warning("reply router produced no usable output; asking again")
        return None
    routed = res.parsed if isinstance(res.parsed, RoutedReply) else None
    answer = routed.option.strip() if routed else None
    if routed and answer in {o["id"] for o in q["options"] if o.get("needs_text")}:
        # Only the extracted part (e.g. the new topic) is the option's text.
        extracted = _clean(routed.text)
        if extracted is None:
            log.info(
                "reply router chose %r without the text it needs; asking again", answer
            )
            return None
        return HumanChoice(answer, extracted)
    if answer in ids or answer == FEEDBACK:
        return HumanChoice(answer, text)
    log.info("reply router answered %r, not an offered option; asking again", answer)
    return None


def _label(q: PendingQuestion, option_id: str | None) -> str | None:
    return next((o["label"] for o in q["options"] if o["id"] == option_id), None)


def _answered(cmd: Command, turn: ChatTurn, state: dict) -> Command:
    """A copy of the handler's command that also records the reply and clears `pending`.

    For a `Command.PARENT` command this lands in the parent graph's state, and the
    subgraph's own state is discarded. So the whole subgraph history goes along
    (e.g. turns from re-asks); `history_reducer` drops what the parent already has.
    A handler that sets `pending` itself keeps its value.
    """
    update = dict(cmd.update or {})
    earlier = (state.get("chat_history") or []) if cmd.graph == Command.PARENT else []
    update["chat_history"] = [*earlier, turn, *update.get("chat_history", [])]
    update.setdefault("pending", None)
    return replace(cmd, update=update)


def make_gate(name: str, handlers: Mapping[GateKind, Handler]) -> Callable:
    """Build the gate node `name`: interrupt with state["pending"], route the reply."""

    async def gate(state: dict, runtime: Runtime[RunContext]) -> Command:
        q: PendingQuestion = state["pending"]
        handler = handlers.get(q["kind"])
        if handler is None:
            raise ValueError(
                f"gate {name!r} has no handler for question kind {q['kind']!r}"
            )

        reply: HumanReply = interrupt(q) or {}
        if not reply.get("option") and _clean(reply.get("text")) is None:
            return Command(goto=name)  # no answer (e.g. NO_REPLY): ask again as is
        # The Cancel button exists in every state, so it wins whatever was offered.
        if reply.get("option") == CANCEL:
            raise RunCancelled(f"cancelled at {q['kind']}")
        choice = await resolve_reply(reply, q, runtime.context.llm)

        text = _clean(reply.get("text"))
        turn = ChatTurn(
            id=uuid4().hex,
            text=text
            or _label(q, choice.option if choice else reply.get("option"))
            or reply.get("option")
            or "",
            author=reply.get("author"),
            in_reply_to=q["kind"],
            topic=state.get("user_topic", ""),
            typed=text is not None,
        )

        if choice is not None and choice.option == CANCEL:  # free text routed to Cancel
            raise RunCancelled(f"cancelled at {q['kind']}")

        needs_text = {o["id"] for o in q["options"] if o.get("needs_text")}
        cmd = None
        if choice is not None and not (choice.option in needs_text and not choice.text):
            cmd = handler(state, choice, runtime.context)
        if cmd is None:
            message = q["message"]
            if not message.startswith(REASK_PREFIX):
                message = REASK_PREFIX + message
            return Command(
                goto=name,
                update={"pending": {**q, "message": message}, "chat_history": [turn]},
            )
        return _answered(cmd, turn, state)

    return gate


def empty_output_handlers() -> dict[GateKind, Handler]:
    """Retry the node that got no usable model output, optionally without thinking.

    The node is the question's `retry_node`. Cancel is handled by the gate.
    """

    def empty_output(
        state: dict, choice: HumanChoice, ctx: RunContext
    ) -> Command | None:
        node = state["pending"]["retry_node"]
        if choice.option == RETRY:
            return Command(goto=node)
        if choice.option == RETRY_NO_THINKING:
            return Command(goto=node, update={"thinking_off_once": True})
        return None

    return {"empty_output": empty_output}
