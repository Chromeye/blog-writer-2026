import pytest
from langgraph.checkpoint.memory import InMemorySaver

from blog_agent.graph.build import build_graph
from blog_agent.graph.hitl import NO_RELEVANT_OPTIONS, PLAN_OPTIONS, question
from blog_agent.runs.stages import (
    EVENT_STAGE,
    STAGES,
    merged_values,
    progress_text,
    stage_for_node,
    stage_for_question,
)
from tests.graph.test_build import INPUT, TOPIC, cfg, ctx_for, script


def test_stage_names():
    assert STAGES == (
        "Researching topic",
        "Approve plan",
        "Writing the article",
        "Feeding back (agent)",
        "Feedback by agent",
        "Finished article",
    )


def test_stage_for_node():
    assert stage_for_node("additional_search") == 1 and stage_for_node("write") == 3
    assert (
        stage_for_node("write_with_feedback") == 4
        and stage_for_node("main_gate") is None
    )


@pytest.mark.parametrize(
    ("node", "stage"),
    [
        ("start_research", 1),
        ("series_queries", 1),
        ("query_select", 1),
        ("tavily_searcher", 1),
        ("deep_researcher", 1),
        ("additional_search", 1),
        ("analyser", 1),
        ("write_check", 3),
        ("write", 3),
        ("validator", 4),
        ("write_with_feedback", 4),
        ("finished", 6),
        ("main_gate", None),
        ("writer_gate", None),
        ("validator_gate", None),
        ("appraiser", None),
        ("writer_graph", None),
        ("graph_validator", None),
    ],
)
def test_every_node_maps(node, stage):
    assert stage_for_node(node) == stage


def test_stage_for_question():
    assert stage_for_question(question("plan_approval", 2, "m", PLAN_OPTIONS)) == 2
    q = question("no_relevant_results", 1, "m", NO_RELEVANT_OPTIONS)
    assert stage_for_question(q) == 1


def test_progress_text_lines():
    assert (
        progress_text({"kind": "sources_found", "count": 1, "tavily_fallbacks": 0})
        == "Found 1 source (0 from search-result text)."
    )
    assert (
        progress_text({"kind": "research_round", "round": 2}) == "Researching, round 2."
    )
    assert (
        progress_text({"kind": "validator_cycle", "cycle": 1, "of": 3})
        == "Reviewer pass 1 of up to 3."
    )
    assert progress_text({"kind": "applying_feedback"}) == "Applying your feedback."
    assert EVENT_STAGE["applying_feedback"] == 4


async def test_merged_values_reads_paused_subgraph():
    g, c, ctx = build_graph(InMemorySaver()), cfg(), ctx_for(script())
    await g.ainvoke(INPUT, c, context=ctx)
    snap = await g.aget_state(c, subgraphs=True)
    assert "article_plan" not in snap.values or not snap.values["article_plan"]
    assert merged_values(snap)["article_plan"] == "PLAN"
    assert merged_values(snap)["user_topic"] == TOPIC


def test_usage_events_are_not_progress_lines():
    assert progress_text({"kind": "llm_usage", "input_tokens": 1}) is None
