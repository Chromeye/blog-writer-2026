"""Research nodes: queries, query selection, search and the failure handlers.

Ported from the prototype (cells 19 and 21). Dead ends that the human can fix
become pending questions routed to a gate; code errors still raise.
"""

import logging
from collections.abc import Callable

from langgraph.runtime import Runtime
from langgraph.types import Command, Send

from blog_agent.graph.context import RunContext
from blog_agent.graph.hitl import (
    ALL_WALLED_OPTIONS,
    CHANGE_TOPIC,
    EMPTY_OUTPUT_OPTIONS,
    LOWER_CUTOFF,
    NO_QUERIES_OPTIONS,
    NO_RELEVANT_OPTIONS,
    RETRY,
    Handler,
    HumanChoice,
    question,
)
from blog_agent.graph.progress import report
from blog_agent.graph.prompts import (
    QuerySelection,
    ResearchQueries,
    query_select_prompt,
    series_queries_prompt,
)
from blog_agent.graph.state import GateKind
from blog_agent.llm.types import LLMOutputError
from blog_agent.research.text import clean_text, html_to_text, is_bad, normalize_title
from blog_agent.research.types import FetchedPage, ResearchDoc, SearchHit

log = logging.getLogger(__name__)

RESEARCH_STAGE = 1
MIN_CUTOFF = 0.1

# Node names, as the graph builder registers them.
START_RESEARCH = "start_research"
SERIES_QUERIES = "series_queries"
QUERY_SELECT = "query_select"
MAIN_SEARCH = "tavily_searcher"
WRITER_SEARCH = "additional_search"
MAIN_GATE = "main_gate"
_SEARCH_NODE_FOR_GATE = {MAIN_GATE: MAIN_SEARCH, "writer_gate": WRITER_SEARCH}

NO_QUERIES_MESSAGE = (
    "I couldn't find search queries that fit this topic. Change the topic, or retry."
)
QUERY_SELECT_EMPTY_MESSAGE = (
    "The model returned no usable answer while choosing the search queries."
)


# --- queries -------------------------------------------------------------------


async def start_research(state: dict) -> dict:
    """Start a research round: clear the previous round's queries."""
    if not state.get("user_topic"):
        raise ValueError("Missing topic")
    update: dict = {"queries": None}
    if not state.get("research_round"):
        update["research_round"] = 1
    return update


def start_query_search(state: dict, runtime: Runtime[RunContext]) -> list[Send]:
    """Round 1 fans the topic out to N query researchers; later rounds send each question."""
    if state.get("research_round", 1) <= 1:
        topic = state["user_topic"]
        n = runtime.context.params.query_researchers
        return [Send(SERIES_QUERIES, {"topic": topic}) for _ in range(n)]
    questions = state.get("additional_questions") or []
    if not questions:
        raise ValueError("Not first run, we should have additional questions")
    return [Send(SERIES_QUERIES, {"topic": q}) for q in questions]


async def series_queries(state: dict, runtime: Runtime[RunContext]) -> dict:
    """One query researcher. `state` is the Send payload: {"topic": str}."""
    ctx = runtime.context
    messages = series_queries_prompt(state["topic"], ctx.params.max_queries, ctx.today)
    try:
        result = await ctx.llm.call("query_gen", messages, schema=ResearchQueries)
    except LLMOutputError as exc:
        # A sibling researcher may still succeed; query_select asks if none did.
        log.warning("query researcher produced no queries: %s", exc)
        return {"queries": []}
    parsed = result.parsed
    return {"queries": parsed.queries if isinstance(parsed, ResearchQueries) else []}


async def query_select(state: dict, runtime: Runtime[RunContext]) -> Command:
    ctx = runtime.context
    topic = state.get("user_topic")
    if not topic:
        raise ValueError("Missing topic")
    queries = state.get("queries") or []

    update: dict = {}
    thinking: bool | None = None
    if state.get("thinking_off_once"):
        thinking = False
        update["thinking_off_once"] = False

    def ask(kind: GateKind, message: str, options, **kw) -> Command:
        pending = question(kind, RESEARCH_STAGE, message, options, **kw)
        return Command(goto=MAIN_GATE, update={**update, "pending": pending})

    if not queries:
        return ask("no_queries", NO_QUERIES_MESSAGE, NO_QUERIES_OPTIONS)

    k = ctx.params.max_selected_queries
    try:
        result = await ctx.llm.call(
            "query_select",
            query_select_prompt(topic, queries, k=k),
            schema=QuerySelection,
            thinking=thinking,
        )
    except LLMOutputError as exc:
        log.warning("query selection failed: %s", exc)
        return ask(
            "empty_output",
            QUERY_SELECT_EMPTY_MESSAGE,
            EMPTY_OUTPUT_OPTIONS,
            retry_node=QUERY_SELECT,
        )

    sel = result.parsed
    if (
        not isinstance(sel, QuerySelection)
        or not sel.has_relevant_queries
        or not sel.queries
    ):
        return ask("no_queries", NO_QUERIES_MESSAGE, NO_QUERIES_OPTIONS)
    return Command(
        goto=MAIN_SEARCH, update={**update, "selected_queries": sel.queries[:k]}
    )


# --- search ----------------------------------------------------------------------


def _usable(raw: str | None, *, clean: bool = True) -> str | None:
    """The text to store, or None if it is walled or too short.

    Wall markers are checked on the raw text, because clean_text drops short
    lines such as a standalone "Join LinkedIn". The stored (cleaned) text must
    pass too, so text that cleaning shrinks below MIN_CHARS is rejected.
    """
    if is_bad(raw):
        return None
    text = clean_text(raw) if clean else raw
    return None if is_bad(text) else text


def _farm_text(page: FetchedPage) -> str | None:
    if page.doc_type == "pdf":
        return _usable(page.text, clean=False)
    return _usable(html_to_text(page.html))


def _to_doc(hit: SearchHit, page: FetchedPage | None) -> ResearchDoc | None:
    """Prefer the farm's text; fall back to Tavily's; None if both are unusable."""
    url = hit["url"]
    meta = {
        "title": hit["title"],
        "url": url,
        "content": hit["content"],
        "score": hit["score"],
        "published_date": hit["published_date"],
    }
    if page is None or page.doc_type == "error":
        status = "error"
    else:
        farm = _farm_text(page)
        if farm is not None:
            return ResearchDoc(**meta, raw=farm, raw_source="farm", farm_status="ok")
        status = "walled"

    tavily = _usable(hit["raw_content"])
    if tavily is None:
        log.info("dropping %s: farm %s and Tavily text unusable", url, status)
        return None
    log.info("using Tavily text for %s (farm %s)", url, status)
    return ResearchDoc(**meta, raw=tavily, raw_source="tavily", farm_status=status)


def _dedupe_by_title(hits: list[SearchHit]) -> list[SearchHit]:
    out: list[SearchHit] = []
    seen: set[str] = set()
    for hit in hits:
        t = normalize_title(hit.get("title"))
        if not t or t not in seen:
            seen.add(t)
            out.append(hit)
    return out


def make_searcher(gate: str, next_node: str, *, name: str | None = None) -> Callable:
    """Build a search node. `name` defaults to the searcher registered next to `gate`."""
    node_name = name or _SEARCH_NODE_FOR_GATE[gate]

    async def searcher(state: dict, runtime: Runtime[RunContext]) -> Command:
        ctx = runtime.context
        params = ctx.params
        selected = state.get("selected_queries") or []
        if not selected:
            raise ValueError("No selected queries")

        override = state.get("relevance_cutoff_override")
        cutoff = override if override is not None else params.doc_relevance_cutoff

        def ask(kind: GateKind, message: str, options, details: dict) -> Command:
            pending = question(
                kind, RESEARCH_STAGE, message, options, details, retry_node=node_name
            )
            return Command(goto=gate, update={"pending": pending})

        hits = await ctx.search.search(
            selected, max_results=params.max_results, topic="news"
        )
        relevant = [h for h in hits if h["score"] > cutoff]
        if not relevant:
            best = sorted(hits, key=lambda h: h["score"], reverse=True)[:3]
            return ask(
                "no_relevant_results",
                f"None of the {len(hits)} search results scored above "
                f"the relevance cutoff of {cutoff}.",
                NO_RELEVANT_OPTIONS,
                {
                    "cutoff": cutoff,
                    "total_results": len(hits),
                    "best": [
                        {"title": h["title"], "url": h["url"], "score": h["score"]}
                        for h in best
                    ],
                    "queries": list(selected),
                },
            )

        kept = _dedupe_by_title(relevant)
        urls = [h["url"] for h in kept]
        pages = await ctx.fetcher.fetch(urls)
        docs = [d for h in kept if (d := _to_doc(h, pages.get(h["url"]))) is not None]
        if not docs:
            return ask(
                "all_walled",
                f"All {len(kept)} relevant results were behind a login wall or empty.",
                ALL_WALLED_OPTIONS,
                {"urls": urls, "queries": list(selected)},
            )

        fallbacks = sum(1 for d in docs if d["farm_status"] != "ok")
        report("sources_found", count=len(docs), tavily_fallbacks=fallbacks)
        return Command(goto=next_node, update={"result_docs": docs})

    searcher.__name__ = node_name
    return searcher


# --- failure handlers --------------------------------------------------------------


def change_topic(text: str | None, in_subgraph: bool) -> Command:
    """Back to start_research with the new topic and a clean slate."""
    return Command(
        graph=Command.PARENT if in_subgraph else None,
        goto=START_RESEARCH,
        update={
            "user_topic": text,
            "research_round": 1,
            "additional_questions": [],
            "relevance_cutoff_override": None,
            "max_cycles_bonus": 0,
            "selected_queries": [],
            "article_plan": "",
            "final_article": "",
            "result_docs": None,  # docs_reducer reset
            "plan_feedback": "",
            "plan_draft": 0,
            "force_plan": False,
            "force_write": False,
            "thinking_off_once": False,
            "feedback_cycles": 0,
            "reached_max_feedbacks": False,
            "last_validator_feedback": "",
            "kept_validator_feedback": "",
            "human_feedback": "",
            "edit_only": False,
        },
    )


def search_failure_handlers(
    search_node: str, *, in_subgraph: bool
) -> dict[GateKind, Handler]:
    def no_relevant(
        state: dict, choice: HumanChoice, ctx: RunContext
    ) -> Command | None:
        if choice.option == LOWER_CUTOFF:
            override = state.get("relevance_cutoff_override")
            current = (
                override if override is not None else ctx.params.doc_relevance_cutoff
            )
            lowered = max(MIN_CUTOFF, round(current - 0.1, 2))
            return Command(
                goto=search_node, update={"relevance_cutoff_override": lowered}
            )
        return all_walled(state, choice, ctx)

    def all_walled(state: dict, choice: HumanChoice, ctx: RunContext) -> Command | None:
        if choice.option == RETRY:
            return Command(goto=search_node)
        if choice.option == CHANGE_TOPIC:
            return change_topic(choice.text, in_subgraph)
        return None

    return {"no_relevant_results": no_relevant, "all_walled": all_walled}


def no_queries_handlers() -> dict[GateKind, Handler]:
    def no_queries(state: dict, choice: HumanChoice, ctx: RunContext) -> Command | None:
        if choice.option == RETRY:
            return Command(goto=START_RESEARCH)
        if choice.option == CHANGE_TOPIC:
            return change_topic(choice.text, in_subgraph=False)
        return None

    return {"no_queries": no_queries}
