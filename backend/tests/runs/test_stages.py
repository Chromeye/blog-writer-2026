import pytest

from blog_agent.graph.hitl import NO_RELEVANT_OPTIONS, PLAN_OPTIONS, question
from blog_agent.runs.stages import STAGES, stage_for_node, stage_for_question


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
