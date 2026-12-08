"""Writer subgraph nodes: plan, plan approval, extra research and the first draft.

Ported from the prototype (cell 26). The plan pauses at the writer gate for
approval; no usable model output becomes a question there; code errors raise.
Nodes that can ask route with Command; the graph must not add fixed out-edges for them.
"""

import logging

from langgraph.graph import END
from langgraph.runtime import Runtime
from langgraph.types import Command

from blog_agent.graph.context import RunContext
from blog_agent.graph.hitl import (
    APPROVE,
    EMPTY_OUTPUT_OPTIONS,
    FEEDBACK,
    PLAN_OPTIONS,
    Handler,
    HumanChoice,
    empty_output_handlers,
    question,
)
from blog_agent.graph.nodes.research import WRITER_SEARCH, search_failure_handlers
from blog_agent.graph.progress import report
from blog_agent.graph.prompts import (
    ArticlePlan,
    DocAnalysis,
    ResearchQueries,
    analyser_prompt,
    chat_notes,
    deep_research_prompt,
    write_check_prompt,
    write_prompt,
)
from blog_agent.graph.state import GateKind, research_limit
from blog_agent.llm.types import LLMOutputError
from blog_agent.research.text import format_docs

log = logging.getLogger(__name__)

RESEARCH_STAGE = 1
PLAN_STAGE = 2
WRITING_STAGE = 3

# Node names, as the graph builder registers them.
WRITER_GATE = "writer_gate"
ANALYSER = "analyser"
DEEP_RESEARCHER = "deep_researcher"
WRITE_CHECK = "write_check"
WRITE = "write"

PLAN_MESSAGE = "Here is the plan. Approve it, or tell me what to change."
ANALYSER_EMPTY_MESSAGE = "The model returned no usable answer while drafting the plan."
DEEP_RESEARCH_EMPTY_MESSAGE = (
    "The model returned no usable answer while turning the open questions into "
    "search queries."
)
WRITE_CHECK_EMPTY_MESSAGE = (
    "The model returned no usable answer while checking the sources against the plan."
)
WRITE_EMPTY_MESSAGE = "The model returned no usable answer while writing the article."


def _thinking(state: dict) -> tuple[bool | None, dict]:
    """The thinking override for this call, and the update that resets the flag."""
    return (False if state.get("thinking_off_once") else None), {
        "thinking_off_once": False
    }


def _ask_empty(stage: int, message: str, retry_node: str, update: dict) -> Command:
    pending = question(
        "empty_output", stage, message, EMPTY_OUTPUT_OPTIONS, retry_node=retry_node
    )
    return Command(goto=WRITER_GATE, update={**update, "pending": pending})


async def analyser(state: dict, runtime: Runtime[RunContext]) -> Command:
    """Draft (or revise) the plan, or ask the researcher more questions."""
    ctx = runtime.context
    params = ctx.params
    docs = state.get("result_docs") or []
    if not docs:
        raise ValueError("There are no downloaded docs.")
    topic = state.get("user_topic", "")
    if not topic:
        raise ValueError("User topic is missing.")

    plan_feedback = state.get("plan_feedback", "")
    # A revision belongs to the plan-approval stage; a first plan to research.
    stage = PLAN_STAGE if plan_feedback else RESEARCH_STAGE
    thinking, update = _thinking(state)
    messages = analyser_prompt(
        topic,
        format_docs(docs, params.max_doc_chars),
        params.word_target,
        previous_plan=state.get("article_plan", ""),
        plan_feedback=plan_feedback,
        force_plan=bool(state.get("force_plan")),
        chat_notes=chat_notes(
            state.get("chat_history", []), state.get("user_topic", "")
        ),
    )
    try:
        result = await ctx.llm.call(
            "analyser", messages, schema=ArticlePlan, thinking=thinking
        )
    except LLMOutputError as exc:
        log.warning("analyser failed: %s", exc)
        return _ask_empty(stage, ANALYSER_EMPTY_MESSAGE, ANALYSER, update)

    res = result.parsed
    if isinstance(res, ArticlePlan) and res.has_enough_material and res.plan:
        draft = state.get("plan_draft", 0) + 1
        pending = question(
            "plan_approval",
            PLAN_STAGE,
            PLAN_MESSAGE,
            PLAN_OPTIONS,
            details={
                "plan": res.plan,
                "draft": draft,
                "sources": len(docs),
                "word_target": params.word_target,
            },
        )
        return Command(
            goto=WRITER_GATE,
            update={
                **update,
                "article_plan": res.plan,
                "additional_questions": [],
                "plan_draft": draft,
                "plan_feedback": "",
                "force_plan": False,
                "pending": pending,
            },
        )
    if isinstance(res, ArticlePlan) and res.questions:
        if state.get("research_round", 1) < research_limit(state, params):
            research = {**update, "additional_questions": res.questions}
            if not plan_feedback:
                # A pending revision keeps the plan the feedback refers to.
                research["article_plan"] = ""
            return Command(goto=DEEP_RESEARCHER, update=research)
        # Out of research rounds: end without an article; the appraiser asks.
        return Command(
            goto=END, update={**update, "additional_questions": res.questions}
        )

    # Neither a plan nor questions: the same dead end as empty output.
    log.warning("analyser returned neither a plan nor questions")
    return _ask_empty(stage, ANALYSER_EMPTY_MESSAGE, ANALYSER, update)


async def deep_researcher(state: dict, runtime: Runtime[RunContext]) -> Command:
    """Turn the analyser's questions into search queries for another round."""
    ctx = runtime.context
    questions = state.get("additional_questions") or []
    if not questions:
        raise ValueError("There are no additional questions to research. Exiting.")

    thinking, update = _thinking(state)
    try:
        result = await ctx.llm.call(
            "query_gen",
            deep_research_prompt(questions, ctx.today),
            schema=ResearchQueries,
            thinking=thinking,
        )
    except LLMOutputError as exc:
        log.warning("deep researcher failed: %s", exc)
        return _ask_empty(
            RESEARCH_STAGE, DEEP_RESEARCH_EMPTY_MESSAGE, DEEP_RESEARCHER, update
        )

    parsed = result.parsed
    raw = parsed.queries if isinstance(parsed, ResearchQueries) else []
    queries = [q.strip() for q in raw if q.strip()]
    if not queries:
        # No usable queries: the same dead end as empty output.
        log.warning("deep researcher returned no queries")
        return _ask_empty(
            RESEARCH_STAGE, DEEP_RESEARCH_EMPTY_MESSAGE, DEEP_RESEARCHER, update
        )

    next_round = state.get("research_round", 1) + 1
    report("research_round", round=next_round)
    return Command(
        goto=WRITER_SEARCH,
        update={**update, "selected_queries": queries, "research_round": next_round},
    )


async def write_check(state: dict, runtime: Runtime[RunContext]) -> Command:
    """Decide whether the sources cover the approved plan."""
    ctx = runtime.context
    plan = state.get("article_plan", "")
    if not plan:
        raise ValueError("There is no plan supplied.")
    if state.get("force_write"):
        # The human chose to write with what we have: no research verdict.
        return Command(goto=WRITE)

    thinking, update = _thinking(state)
    docs_text = format_docs(state.get("result_docs") or [], ctx.params.max_doc_chars)
    try:
        result = await ctx.llm.call(
            "analyser",
            write_check_prompt(plan, docs_text),
            schema=DocAnalysis,
            thinking=thinking,
        )
    except LLMOutputError as exc:
        log.warning("write check failed: %s", exc)
        return _ask_empty(WRITING_STAGE, WRITE_CHECK_EMPTY_MESSAGE, WRITE_CHECK, update)

    res = result.parsed
    if isinstance(res, DocAnalysis) and res.verdict == "write":
        return Command(goto=WRITE, update=update)
    if isinstance(res, DocAnalysis) and res.verdict == "research" and res.questions:
        return Command(
            goto=END, update={**update, "additional_questions": res.questions}
        )
    raise ValueError("Research requested, but no additional questions posed.")


async def write(state: dict, runtime: Runtime[RunContext]) -> Command:
    """Write the first draft from the plan, the sources and the company's tone."""
    ctx = runtime.context
    params = ctx.params
    thinking, update = _thinking(state)
    messages = write_prompt(
        state.get("article_plan", ""),
        format_docs(state.get("result_docs") or [], params.max_doc_chars),
        ctx.tone.sample(state.get("company", "")),
        params.instructions,
        chat_notes(state.get("chat_history", []), state.get("user_topic", "")),
    )
    try:
        result = await ctx.llm.call("writer", messages, thinking=thinking)
    except LLMOutputError as exc:
        log.warning("writer failed: %s", exc)
        return _ask_empty(WRITING_STAGE, WRITE_EMPTY_MESSAGE, WRITE, update)
    return Command(
        goto=END,
        update={**update, "final_article": result.text, "force_write": False},
    )


def writer_start(state: dict) -> str:
    """Entry of the writer subgraph: "write with what we have" reuses an approved plan.

    Without a plan, or with plan feedback still pending, the analyser plans first.
    """
    if (
        state.get("force_write")
        and state.get("article_plan")
        and not state.get("plan_feedback")
    ):
        return WRITE
    return ANALYSER


def writer_gate_handlers() -> dict[GateKind, Handler]:
    def plan_approval(
        state: dict, choice: HumanChoice, ctx: RunContext
    ) -> Command | None:
        if choice.option == APPROVE:
            return Command(goto=WRITE_CHECK)
        if choice.option == FEEDBACK:
            return Command(goto=ANALYSER, update={"plan_feedback": choice.text})
        return None

    return {
        "plan_approval": plan_approval,
        **empty_output_handlers(),
        **search_failure_handlers(WRITER_SEARCH, in_subgraph=True),
    }
