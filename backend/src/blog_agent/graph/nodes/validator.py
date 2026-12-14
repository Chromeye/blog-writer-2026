"""Validator subgraph nodes: review the draft and apply feedback.

Ported from the prototype (cell 32). The review loop is quiet; when the
reviewer model gives no usable output the human decides at the validator gate.
Nodes that can ask route with Command; the graph must not add fixed out-edges for them.
"""

import logging

from langgraph.graph import END
from langgraph.runtime import Runtime
from langgraph.types import Command

from blog_agent.graph.context import RunContext
from blog_agent.graph.hitl import (
    EMPTY_OUTPUT_OPTIONS,
    FINISH,
    OVERRIDE,
    RETRY_NO_THINKING,
    VALIDATOR_EMPTY_OPTIONS,
    Handler,
    HumanChoice,
    empty_output_handlers,
    question,
)
from blog_agent.graph.progress import report
from blog_agent.graph.prompts import (
    chat_notes,
    validator_prompt,
    write_with_feedback_prompt,
)
from blog_agent.graph.state import GateKind
from blog_agent.llm.types import LLMOutputError
from blog_agent.research.text import format_docs

log = logging.getLogger(__name__)

FEEDING_BACK_STAGE = 4
FEEDBACK_BY_AGENT_STAGE = 5

# Node names, as the graph builder registers them.
VALIDATOR_GATE = "validator_gate"
VALIDATOR = "validator"
WRITE_WITH_FEEDBACK = "write_with_feedback"

PASS = "_PASS_"

VALIDATOR_EMPTY_MESSAGE = (
    "The reviewer model returned no usable feedback. Retry without thinking, "
    "type your own feedback, or finish the article as it is."
)
EDITOR_EMPTY_MESSAGE = (
    "The model returned no usable answer while applying the feedback to the article."
)


def _thinking(state: dict) -> tuple[bool | None, dict]:
    """The thinking override for this call, and the update that resets the flag."""
    return (False if state.get("thinking_off_once") else None), {
        "thinking_off_once": False
    }


async def validator(state: dict, runtime: Runtime[RunContext]) -> Command:
    """Review the draft against the plan and instructions: pass, or give feedback."""
    ctx = runtime.context
    params = ctx.params
    article = state.get("final_article")
    plan = state.get("article_plan")
    if not article or not plan:
        raise ValueError("Both article and plan are required here!")

    cycles = state.get("feedback_cycles", 0)
    # Counts validator passes: one per feedback round, plus the last check.
    report("validator_cycle", cycle=cycles + 1, of=params.max_feedback_cycles + 1)

    thinking, update = _thinking(state)
    try:
        result = await ctx.llm.call(
            "validator",
            validator_prompt(plan, article, params.instructions),
            thinking=thinking,
        )
    except LLMOutputError as exc:
        log.warning("validator failed: %s", exc)
        pending = question(
            "validator_empty",
            FEEDBACK_BY_AGENT_STAGE,
            VALIDATOR_EMPTY_MESSAGE,
            VALIDATOR_EMPTY_OPTIONS,
            details={
                "draft": article,
                "feedback": state.get("last_validator_feedback", ""),
            },
        )
        return Command(goto=VALIDATOR_GATE, update={**update, "pending": pending})

    text = result.text.strip()
    if PASS in text:
        return Command(
            goto=END,
            update={
                **update,
                "reached_max_feedbacks": False,
                "last_validator_feedback": "",
            },
        )
    if cycles >= params.max_feedback_cycles:
        return Command(
            goto=END,
            update={
                **update,
                "reached_max_feedbacks": True,
                "last_validator_feedback": text,
                "kept_validator_feedback": text,
            },
        )
    return Command(
        goto=WRITE_WITH_FEEDBACK,
        update={
            **update,
            "feedback": text,
            "feedback_cycles": cycles + 1,
            "last_validator_feedback": text,
            "kept_validator_feedback": text,
        },
    )


async def write_with_feedback(state: dict, runtime: Runtime[RunContext]) -> Command:
    """Apply the editor's and the reviewer's feedback to the article."""
    ctx = runtime.context
    human = state.get("human_feedback", "")
    reviewer = state.get("feedback", "")
    if not human and not reviewer:
        raise ValueError("There should be feedback if this is routed here.")
    article = state.get("final_article")
    plan = state.get("article_plan")
    if not article or not plan:
        raise ValueError("Both article and plan are required here!")

    parts = []
    if human:
        parts.append(f"Editor feedback:\n{human}")
    if reviewer:
        parts.append(f"Reviewer feedback:\n{reviewer}")

    edit_only = bool(state.get("edit_only"))
    if edit_only:
        report("applying_feedback")
    thinking, update = _thinking(state)
    messages = write_with_feedback_prompt(
        "\n\n".join(parts),
        article,
        plan,
        format_docs(state.get("result_docs") or [], ctx.params.max_doc_chars),
        chat_notes(state.get("chat_history", []), state.get("user_topic", "")),
    )
    try:
        result = await ctx.llm.call("writer", messages, thinking=thinking)
    except LLMOutputError as exc:
        log.warning("editor failed: %s", exc)
        pending = question(
            "empty_output",
            FEEDING_BACK_STAGE,
            EDITOR_EMPTY_MESSAGE,
            EMPTY_OUTPUT_OPTIONS,
            retry_node=WRITE_WITH_FEEDBACK,
        )
        return Command(goto=VALIDATOR_GATE, update={**update, "pending": pending})
    done = {"final_article": result.text, "feedback": "", "human_feedback": ""}
    if edit_only:
        # A human pass on a finished article: one rewrite, no agent review.
        return Command(goto=END, update={**update, **done, "edit_only": False})
    return Command(goto=VALIDATOR, update={**update, **done})


def validator_start(state: dict) -> str:
    """Entry of the validator subgraph: a human-feedback pass edits first."""
    return WRITE_WITH_FEEDBACK if state.get("human_feedback") else VALIDATOR


def validator_gate_handlers() -> dict[GateKind, Handler]:
    def validator_empty(
        state: dict, choice: HumanChoice, ctx: RunContext
    ) -> Command | None:
        if choice.option == RETRY_NO_THINKING:
            return Command(goto=VALIDATOR, update={"thinking_off_once": True})
        if choice.option == OVERRIDE:
            return Command(
                goto=WRITE_WITH_FEEDBACK, update={"human_feedback": choice.text}
            )
        if choice.option == FINISH:
            return Command(
                goto=END,
                update={"reached_max_feedbacks": False, "last_validator_feedback": ""},
            )
        return None

    return {"validator_empty": validator_empty, **empty_output_handlers()}
