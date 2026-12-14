import uuid

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, Send

from blog_agent.graph.context import RunContext, RunParams
from blog_agent.graph.hitl import (
    ALL_WALLED_OPTIONS,
    CHANGE_TOPIC,
    EMPTY_OUTPUT_OPTIONS,
    FEEDBACK,
    LOWER_CUTOFF,
    NO_QUERIES_OPTIONS,
    NO_RELEVANT_OPTIONS,
    RETRY,
    HumanChoice,
    make_gate,
)
from blog_agent.graph.nodes.research import (
    change_topic,
    make_searcher,
    no_queries_handlers,
    query_select,
    search_failure_handlers,
    series_queries,
    start_query_search,
    start_research,
)
from blog_agent.graph.prompts import QuerySelection, ResearchQueries
from blog_agent.graph.state import ResearcherState
from blog_agent.llm.types import EmptyLLMOutput
from blog_agent.research.text import clean_text, html_to_text
from blog_agent.research.types import FetchedPage
from tests.fakes import FakeFetcher, FakeLLM, FakeSearch, make_ctx, make_hit, ok


def rt(**overrides) -> Runtime[RunContext]:
    return Runtime(context=make_ctx(**overrides))


def article(word: str, lines: int = 30) -> str:
    """Text that survives clean_text and is long enough for is_bad."""
    return "\n".join(
        f"The {word} report sentence number {i} carries several useful words."
        for i in range(lines)
    )


def html_page(text: str) -> str:
    paras = "".join(f"<p>{line}</p>" for line in text.splitlines())
    return f"<html><head><title>T</title></head><body><article>{paras}</article></body></html>"


def html(url: str, text: str) -> FetchedPage:
    return FetchedPage(
        requested_url=url,
        final_url=url,
        html=html_page(text),
        text=None,
        doc_type="html",
    )


def error(url: str) -> FetchedPage:
    return FetchedPage(
        requested_url=url, final_url=url, html=None, text=None, doc_type="error"
    )


def _ids(opts):
    return [o["id"] for o in opts]


SEARCH_STATE = {"user_topic": "t", "selected_queries": ["q1", "q2"]}
searcher = make_searcher("main_gate", "writer_graph")


# --- start_research / start_query_search ---------------------------------------


async def test_start_research_resets_queries_and_sets_first_round():
    assert await start_research({"user_topic": "t"}) == {
        "queries": None,
        "research_round": 1,
    }


async def test_start_research_keeps_a_later_round():
    assert await start_research({"user_topic": "t", "research_round": 2}) == {
        "queries": None
    }


async def test_start_research_missing_topic_raises():
    with pytest.raises(ValueError, match="Missing topic"):
        await start_research({"user_topic": ""})


def test_start_query_search_first_round_fans_out_topic():
    sends = start_query_search({"user_topic": "t", "research_round": 1}, rt())
    assert sends == [Send("series_queries", {"topic": "t"})] * 3


def test_start_query_search_uses_query_researchers():
    ctx_rt = rt(params=RunParams(query_researchers=2))
    assert (
        len(start_query_search({"user_topic": "t", "research_round": 1}, ctx_rt)) == 2
    )


def test_start_query_search_later_round_sends_each_question():
    state = {"user_topic": "t", "research_round": 2, "additional_questions": ["a", "b"]}
    assert start_query_search(state, rt()) == [
        Send("series_queries", {"topic": "a"}),
        Send("series_queries", {"topic": "b"}),
    ]


def test_start_query_search_later_round_without_questions_raises():
    with pytest.raises(ValueError, match="additional questions"):
        start_query_search({"user_topic": "t", "research_round": 2}, rt())


# --- series_queries ------------------------------------------------------------


async def test_series_queries_structured():
    llm = FakeLLM({"query_gen": [ok(parsed=ResearchQueries(queries=["a", "b"]))]})
    out = await series_queries({"topic": "AI video"}, rt(llm=llm))
    assert out == {"queries": ["a", "b"]}
    role, _, messages = llm.calls[0]
    assert role == "query_gen"
    assert "Topic: AI video" in messages[1]["content"]
    assert "list of 3 precise search queries" in messages[1]["content"]
    assert "2026-12-07" in messages[0]["content"]


async def test_series_queries_empty_output_yields_none():
    llm = FakeLLM({"query_gen": [EmptyLLMOutput("query_gen")]})
    assert await series_queries({"topic": "t"}, rt(llm=llm)) == {"queries": []}


# --- query_select ----------------------------------------------------------------


QS_STATE = {"user_topic": "t", "queries": ["a", "b", "c"]}


async def test_query_select_selects_and_goes_to_search():
    llm = FakeLLM(
        {
            "query_select": [
                ok(parsed=QuerySelection(has_relevant_queries=True, queries=["x", "y"]))
            ]
        }
    )
    cmd = await query_select(QS_STATE, rt(llm=llm))
    assert cmd.goto == "tavily_searcher"
    assert cmd.update == {"selected_queries": ["x", "y"]}
    role, thinking, messages = llm.calls[0]
    assert role == "query_select" and thinking is None
    assert "Create up to 3 queries" in messages[1]["content"]
    assert "a\nb\nc" in messages[1]["content"]


async def test_query_select_keeps_at_most_k():
    llm = FakeLLM(
        {
            "query_select": [
                ok(
                    parsed=QuerySelection(
                        has_relevant_queries=True, queries=["x", "y", "z"]
                    )
                )
            ]
        }
    )
    cmd = await query_select(
        QS_STATE, rt(llm=llm, params=RunParams(max_selected_queries=2))
    )
    assert cmd.update["selected_queries"] == ["x", "y"]
    assert "Create up to 2 queries" in llm.calls[0][2][1]["content"]


async def test_query_select_no_queries_asks():
    llm = FakeLLM(
        {"query_select": [ok(parsed=QuerySelection(has_relevant_queries=False))]}
    )
    cmd = await query_select(QS_STATE, rt(llm=llm))
    assert cmd.goto == "main_gate"
    pending = cmd.update["pending"]
    assert pending["kind"] == "no_queries" and pending["stage"] == 1
    assert _ids(pending["options"]) == _ids(NO_QUERIES_OPTIONS)


async def test_query_select_relevant_but_empty_list_asks():
    llm = FakeLLM(
        {
            "query_select": [
                ok(parsed=QuerySelection(has_relevant_queries=True, queries=[]))
            ]
        }
    )
    cmd = await query_select(QS_STATE, rt(llm=llm))
    assert cmd.update["pending"]["kind"] == "no_queries"


async def test_query_select_without_queries_asks_without_calling_the_model():
    llm = FakeLLM({})
    cmd = await query_select({"user_topic": "t", "queries": []}, rt(llm=llm))
    assert cmd.goto == "main_gate"
    assert cmd.update["pending"]["kind"] == "no_queries"
    assert llm.calls == []


async def test_query_select_missing_topic_raises():
    with pytest.raises(ValueError, match="topic"):
        await query_select({"queries": ["a"]}, rt())


async def test_query_select_empty_output_asks():
    llm = FakeLLM({"query_select": [EmptyLLMOutput("query_select")]})
    cmd = await query_select(QS_STATE, rt(llm=llm))
    assert cmd.goto == "main_gate"
    pending = cmd.update["pending"]
    assert pending["kind"] == "empty_output"
    assert pending["retry_node"] == "query_select"
    assert _ids(pending["options"]) == _ids(EMPTY_OUTPUT_OPTIONS)


async def test_query_select_honours_thinking_off_once():
    llm = FakeLLM(
        {
            "query_select": [
                ok(parsed=QuerySelection(has_relevant_queries=True, queries=["x"]))
            ]
        }
    )
    cmd = await query_select({**QS_STATE, "thinking_off_once": True}, rt(llm=llm))
    assert llm.calls[0][1] is False
    assert cmd.update["thinking_off_once"] is False


async def test_query_select_resets_thinking_off_once_on_failure_too():
    llm = FakeLLM({"query_select": [EmptyLLMOutput("query_select")]})
    cmd = await query_select({**QS_STATE, "thinking_off_once": True}, rt(llm=llm))
    assert cmd.update["thinking_off_once"] is False


# --- searcher ----------------------------------------------------------------------


async def test_searcher_below_cutoff_asks_with_details():
    search = FakeSearch(
        [
            [
                make_hit("u1", 0.3),
                make_hit("u2", 0.4),
                make_hit("u3", 0.1),
                make_hit("u4", 0.35),
            ]
        ]
    )
    fetcher = FakeFetcher({})
    cmd = await searcher(SEARCH_STATE, rt(search=search, fetcher=fetcher))
    assert cmd.goto == "main_gate"
    pending = cmd.update["pending"]
    assert pending["kind"] == "no_relevant_results" and pending["stage"] == 1
    assert pending["retry_node"] == "tavily_searcher"
    assert _ids(pending["options"]) == _ids(NO_RELEVANT_OPTIONS)
    d = pending["details"]
    assert d["cutoff"] == 0.5 and d["total_results"] == 4
    assert d["best"] == [
        {"title": "Title for u2", "url": "u2", "score": 0.4},
        {"title": "Title for u4", "url": "u4", "score": 0.35},
        {"title": "Title for u1", "url": "u1", "score": 0.3},
    ]
    assert d["queries"] == ["q1", "q2"]
    assert search.calls == [(["q1", "q2"], 2, "news")]
    assert fetcher.calls == []


async def test_searcher_cutoff_is_strict():
    search = FakeSearch([[make_hit("u1", 0.5)]])
    cmd = await searcher(SEARCH_STATE, rt(search=search))
    assert cmd.update["pending"]["kind"] == "no_relevant_results"


async def test_searcher_uses_cutoff_override():
    search = FakeSearch([[make_hit("u1", 0.3, raw=article("tavily"))]])
    cmd = await searcher(
        {**SEARCH_STATE, "relevance_cutoff_override": 0.2}, rt(search=search)
    )
    assert cmd.goto == "writer_graph"
    assert [d["url"] for d in cmd.update["result_docs"]] == ["u1"]


async def test_searcher_prefers_farm_text():
    hit = make_hit("u1", 0.9, raw=article("tavily"))
    fetcher = FakeFetcher({"u1": html("u1", article("farm"))})
    cmd = await searcher(SEARCH_STATE, rt(search=FakeSearch([[hit]]), fetcher=fetcher))
    assert cmd.goto == "writer_graph"
    (doc,) = cmd.update["result_docs"]
    assert doc["raw_source"] == "farm" and doc["farm_status"] == "ok"
    assert doc["raw"] == clean_text(html_to_text(html_page(article("farm"))))
    assert "farm report sentence number 0" in doc["raw"]
    assert doc["title"] == "Title for u1" and doc["url"] == "u1"
    assert doc["score"] == 0.9 and doc["content"] == "short summary"
    assert "raw_content" not in doc
    assert fetcher.calls == [["u1"]]


async def test_searcher_uses_pdf_text():
    text = article("pdf")
    page = FetchedPage(
        requested_url="u1", final_url="u1", html=None, text=text, doc_type="pdf"
    )
    cmd = await searcher(
        SEARCH_STATE,
        rt(
            search=FakeSearch([[make_hit("u1", 0.9)]]),
            fetcher=FakeFetcher({"u1": page}),
        ),
    )
    (doc,) = cmd.update["result_docs"]
    assert doc["raw"] == text and doc["raw_source"] == "farm"


async def test_searcher_falls_back_to_tavily_on_fetch_error():
    hit = make_hit("u1", 0.9, raw=article("tavily"))
    fetcher = FakeFetcher({"u1": error("u1")})
    cmd = await searcher(SEARCH_STATE, rt(search=FakeSearch([[hit]]), fetcher=fetcher))
    (doc,) = cmd.update["result_docs"]
    assert doc["raw_source"] == "tavily" and doc["farm_status"] == "error"
    assert doc["raw"] == clean_text(article("tavily"))


async def test_searcher_falls_back_to_tavily_when_url_missing_from_fetch():
    class NoPages:
        async def fetch(self, urls):
            return {}

    hit = make_hit("u1", 0.9, raw=article("tavily"))
    cmd = await searcher(
        SEARCH_STATE, rt(search=FakeSearch([[hit]]), fetcher=NoPages())
    )
    (doc,) = cmd.update["result_docs"]
    assert doc["raw_source"] == "tavily" and doc["farm_status"] == "error"


async def test_searcher_falls_back_to_tavily_when_walled():
    walled = "Sign in to view this post and the rest of the conversation.\n" + article(
        "farm"
    )
    hit = make_hit("u1", 0.9, raw=article("tavily"))
    fetcher = FakeFetcher({"u1": html("u1", walled)})
    cmd = await searcher(SEARCH_STATE, rt(search=FakeSearch([[hit]]), fetcher=fetcher))
    (doc,) = cmd.update["result_docs"]
    assert doc["farm_status"] == "walled" and doc["raw_source"] == "tavily"
    assert doc["raw"] == clean_text(article("tavily"))


async def test_searcher_detects_standalone_wall_marker_before_cleaning():
    # "Join LinkedIn" is under 3 words, so clean_text would drop it.
    walled = "Join LinkedIn\n" + article("farm")
    hit = make_hit("u1", 0.9, raw=article("tavily"))
    fetcher = FakeFetcher({"u1": html("u1", walled)})
    cmd = await searcher(SEARCH_STATE, rt(search=FakeSearch([[hit]]), fetcher=fetcher))
    (doc,) = cmd.update["result_docs"]
    assert doc["farm_status"] == "walled" and doc["raw_source"] == "tavily"
    assert doc["raw"] == clean_text(article("tavily"))


async def test_searcher_detects_standalone_wall_marker_in_tavily_text():
    hit = make_hit("u1", 0.9, raw="authwall\n" + article("tavily"))
    fetcher = FakeFetcher({"u1": error("u1")})
    cmd = await searcher(SEARCH_STATE, rt(search=FakeSearch([[hit]]), fetcher=fetcher))
    assert cmd.update["pending"]["kind"] == "all_walled"


async def test_searcher_short_cleaned_farm_text_is_walled():
    # Long raw text made of short lines: it passes MIN_CHARS before cleaning,
    # but clean_text drops every line.
    short_lines = "\n".join(f"word{i} two" for i in range(200))
    hit = make_hit("u1", 0.9, raw=article("tavily"))
    fetcher = FakeFetcher({"u1": html("u1", short_lines)})
    cmd = await searcher(SEARCH_STATE, rt(search=FakeSearch([[hit]]), fetcher=fetcher))
    (doc,) = cmd.update["result_docs"]
    assert doc["farm_status"] == "walled"


async def test_searcher_treats_short_farm_text_as_walled():
    hit = make_hit("u1", 0.9, raw=article("tavily"))
    fetcher = FakeFetcher({"u1": html("u1", article("farm", lines=2))})
    cmd = await searcher(SEARCH_STATE, rt(search=FakeSearch([[hit]]), fetcher=fetcher))
    (doc,) = cmd.update["result_docs"]
    assert doc["farm_status"] == "walled"


async def test_searcher_drops_doc_when_both_bad():
    hits = [make_hit("u1", 0.9, raw=None), make_hit("u2", 0.9, raw=article("tavily"))]
    fetcher = FakeFetcher({"u1": error("u1"), "u2": error("u2")})
    cmd = await searcher(SEARCH_STATE, rt(search=FakeSearch([hits]), fetcher=fetcher))
    assert [d["url"] for d in cmd.update["result_docs"]] == ["u2"]


async def test_searcher_drops_walled_and_asks_when_none_left():
    hits = [make_hit("u1", 0.9, raw=None), make_hit("u2", 0.8, raw="too short")]
    fetcher = FakeFetcher({"u2": html("u2", "Sign in to view")})
    cmd = await searcher(SEARCH_STATE, rt(search=FakeSearch([hits]), fetcher=fetcher))
    assert cmd.goto == "main_gate"
    pending = cmd.update["pending"]
    assert pending["kind"] == "all_walled" and pending["stage"] == 1
    assert pending["retry_node"] == "tavily_searcher"
    assert _ids(pending["options"]) == _ids(ALL_WALLED_OPTIONS)
    assert "result_docs" not in cmd.update


async def test_searcher_dedupes_titles():
    hits = [
        make_hit("u1", 0.9, title="Big News | Site A", raw=article("one")),
        make_hit("u2", 0.8, title="big   news | Site B", raw=article("two")),
        make_hit("u3", 0.2, title="Other", raw=article("three")),
        make_hit("u4", 0.7, title="Fresh story", raw=article("four")),
    ]
    fetcher = FakeFetcher({})
    cmd = await searcher(SEARCH_STATE, rt(search=FakeSearch([hits]), fetcher=fetcher))
    assert fetcher.calls == [["u1", "u4"]]
    assert [d["url"] for d in cmd.update["result_docs"]] == ["u1", "u4"]


async def test_writer_searcher_routes_to_its_own_nodes():
    writer_searcher = make_searcher("writer_gate", "analyser")
    hit = make_hit("u1", 0.9, raw=article("tavily"))
    cmd = await writer_searcher(SEARCH_STATE, rt(search=FakeSearch([[hit]])))
    assert cmd.goto == "analyser"
    cmd = await writer_searcher(
        SEARCH_STATE, rt(search=FakeSearch([[make_hit("u", 0.1)]]))
    )
    assert cmd.goto == "writer_gate"
    assert cmd.update["pending"]["retry_node"] == "additional_search"


async def test_searcher_without_selected_queries_raises():
    with pytest.raises(ValueError, match="No selected queries"):
        await searcher({"user_topic": "t", "selected_queries": []}, rt())


async def test_searcher_reports_sources_found():
    hits = [
        make_hit("u1", 0.9, raw=article("one")),
        make_hit("u2", 0.8, raw=article("two")),
    ]
    ctx = make_ctx(
        search=FakeSearch([hits]),
        fetcher=FakeFetcher({"u1": html("u1", article("farm"))}),
    )
    g = StateGraph(ResearcherState, context_schema=RunContext)
    g.add_node("tavily_searcher", searcher)
    g.add_node("writer_graph", lambda s: {})
    g.add_edge(START, "tavily_searcher")
    g.add_edge("writer_graph", END)
    events = [
        e
        async for e in g.compile().astream(
            SEARCH_STATE, context=ctx, stream_mode="custom"
        )
    ]
    assert events == [{"kind": "sources_found", "count": 2, "tavily_fallbacks": 1}]


# --- failure handlers ----------------------------------------------------------------


CHANGED = {
    "user_topic": "new t",
    "research_round": 1,
    "additional_questions": [],
    "relevance_cutoff_override": None,
    "max_cycles_bonus": 0,
    "selected_queries": [],
    "article_plan": "",
    "final_article": "",
    "result_docs": None,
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
}


def test_lower_cutoff_floor():
    h = search_failure_handlers("tavily_searcher", in_subgraph=False)[
        "no_relevant_results"
    ]
    choice = HumanChoice(LOWER_CUTOFF, None)
    cmd = h({}, choice, make_ctx())
    assert cmd.goto == "tavily_searcher"
    assert cmd.update == {"relevance_cutoff_override": 0.4}
    cmd = h({"relevance_cutoff_override": 0.15}, choice, make_ctx())
    assert cmd.update == {"relevance_cutoff_override": 0.1}
    cmd = h({"relevance_cutoff_override": 0.1}, choice, make_ctx())
    assert cmd.update == {"relevance_cutoff_override": 0.1}


def test_retry_goes_back_to_the_search_node():
    handlers = search_failure_handlers("additional_search", in_subgraph=True)
    for kind in ("no_relevant_results", "all_walled"):
        cmd = handlers[kind]({}, HumanChoice(RETRY, None), make_ctx())
        assert cmd.goto == "additional_search" and cmd.graph is None


def test_change_topic_from_main_graph_starts_clean():
    handlers = search_failure_handlers("tavily_searcher", in_subgraph=False)
    for kind in ("no_relevant_results", "all_walled"):
        cmd = handlers[kind]({}, HumanChoice(CHANGE_TOPIC, "new t"), make_ctx())
        assert cmd.goto == "start_research" and cmd.graph is None
        assert cmd.update == CHANGED


def test_change_topic_resets_everything():
    for in_subgraph, graph in ((False, None), (True, Command.PARENT)):
        cmd = change_topic("new t", in_subgraph=in_subgraph)
        assert cmd.graph == graph and cmd.goto == "start_research"
        assert cmd.update == CHANGED


def test_change_topic_from_subgraph_targets_parent():
    cmd = search_failure_handlers("additional_search", in_subgraph=True)[
        "no_relevant_results"
    ]({}, HumanChoice(CHANGE_TOPIC, "new t"), make_ctx())
    assert cmd.graph == Command.PARENT and cmd.goto == "start_research"
    assert cmd.update["user_topic"] == "new t"
    assert cmd.update == CHANGED


def test_search_handlers_reask_on_other_choices():
    handlers = search_failure_handlers("tavily_searcher", in_subgraph=False)
    assert (
        handlers["no_relevant_results"]({}, HumanChoice(FEEDBACK, "hm"), make_ctx())
        is None
    )
    assert (
        handlers["all_walled"]({}, HumanChoice(LOWER_CUTOFF, None), make_ctx()) is None
    )
    assert set(handlers) == {"no_relevant_results", "all_walled"}


def test_no_queries_handlers():
    h = no_queries_handlers()["no_queries"]
    cmd = h({}, HumanChoice(RETRY, None), make_ctx())
    assert cmd.goto == "start_research" and cmd.graph is None and not cmd.update
    cmd = h({}, HumanChoice(CHANGE_TOPIC, "new t"), make_ctx())
    assert cmd.goto == "start_research" and cmd.update == CHANGED
    assert h({}, HumanChoice(FEEDBACK, "hm"), make_ctx()) is None
    assert set(no_queries_handlers()) == {"no_queries"}


# --- graph level -------------------------------------------------------------------


def research_graph():
    g = StateGraph(ResearcherState, context_schema=RunContext)
    g.add_node("start_research", start_research)
    g.add_node("series_queries", series_queries)
    g.add_node("query_select", query_select)
    g.add_node("tavily_searcher", searcher)
    g.add_node("writer_graph", lambda s: {})
    g.add_node(
        "main_gate",
        make_gate(
            "main_gate",
            {
                **no_queries_handlers(),
                **search_failure_handlers("tavily_searcher", in_subgraph=False),
            },
        ),
    )
    g.add_edge(START, "start_research")
    g.add_conditional_edges("start_research", start_query_search, ["series_queries"])
    g.add_edge("series_queries", "query_select")
    g.add_edge("writer_graph", END)
    return g.compile(checkpointer=InMemorySaver())


def _gen(*queries):
    return ok(parsed=ResearchQueries(queries=list(queries)))


def _sel(*queries):
    return ok(parsed=QuerySelection(has_relevant_queries=True, queries=list(queries)))


def _cfg():
    return {"configurable": {"thread_id": uuid.uuid4().hex}}


async def test_graph_fans_out_queries_and_selects():
    llm = FakeLLM(
        {
            "query_gen": [_gen("a1", "a2"), _gen("b1"), EmptyLLMOutput("query_gen")],
            "query_select": [_sel("s1", "s2")],
        }
    )
    hit = make_hit("https://a.example/1", 0.9, raw=article("tavily"))
    ctx = make_ctx(llm=llm, search=FakeSearch([[hit]]))
    out = await research_graph().ainvoke({"user_topic": "t"}, _cfg(), context=ctx)
    gen_calls = [c for c in llm.calls if c[0] == "query_gen"]
    assert len(gen_calls) == 3
    assert sorted(out["queries"]) == ["a1", "a2", "b1"]
    select_prompt = next(c for c in llm.calls if c[0] == "query_select")[2][1][
        "content"
    ]
    for q in ("a1", "a2", "b1"):
        assert q in select_prompt
    assert out["selected_queries"] == ["s1", "s2"]
    assert [d["url"] for d in out["result_docs"]] == ["https://a.example/1"]
    assert out["research_round"] == 1


async def test_graph_lower_cutoff_retries_the_search():
    llm = FakeLLM({"query_gen": [_gen("a")] * 3, "query_select": [_sel("s")]})
    search = FakeSearch(
        [
            [make_hit("https://a.example/1", 0.45, raw=article("tavily"))],
            [make_hit("https://a.example/1", 0.45, raw=article("tavily"))],
        ]
    )
    ctx = make_ctx(llm=llm, search=search)
    g, cfg = research_graph(), _cfg()
    out = await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    assert out["__interrupt__"][0].value["kind"] == "no_relevant_results"
    out = await g.ainvoke(Command(resume={"option": "lower_cutoff"}), cfg, context=ctx)
    assert "__interrupt__" not in out
    assert out["relevance_cutoff_override"] == 0.4
    assert [d["url"] for d in out["result_docs"]] == ["https://a.example/1"]


async def test_graph_change_topic_restarts_clean():
    llm = FakeLLM(
        {
            "query_gen": [_gen("old")] * 3 + [_gen("new")] * 3,
            "query_select": [_sel("s-old"), _sel("s-new")],
        }
    )
    search = FakeSearch(
        [
            [make_hit("https://a.example/1", 0.1)],
            [make_hit("https://b.example/2", 0.9, raw=article("tavily"))],
        ]
    )
    ctx = make_ctx(llm=llm, search=search)
    g, cfg = research_graph(), _cfg()
    await g.ainvoke({"user_topic": "old topic"}, cfg, context=ctx)
    out = await g.ainvoke(
        Command(resume={"option": "change_topic", "text": "new topic"}),
        cfg,
        context=ctx,
    )
    assert out["user_topic"] == "new topic"
    assert out["queries"] == ["new", "new", "new"]
    new_gen = [c for c in llm.calls if c[0] == "query_gen"][3:]
    assert all("Topic: new topic" in c[2][1]["content"] for c in new_gen)
    assert out["selected_queries"] == ["s-new"]
    assert [d["url"] for d in out["result_docs"]] == ["https://b.example/2"]
    assert out["pending"] is None
