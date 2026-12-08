from blog_agent.graph.context import RunParams
from blog_agent.graph.state import (
    ChatTurn,
    docs_reducer,
    history_reducer,
    queries_reducer,
    research_limit,
)
from tests.fakes import make_hit


def _doc(url: str) -> dict:
    h = make_hit(url)
    return {**h, "raw": "r", "raw_source": "tavily", "farm_status": "ok"}


def test_docs_reducer_dedupes_by_url():
    a, b = _doc("https://a.example"), _doc("https://b.example")
    assert docs_reducer([a], [a, b]) == [a, b]
    assert docs_reducer(None, [a]) == [a]


def test_queries_reducer_none_resets():
    assert queries_reducer(["a"], None) == []


def test_queries_reducer_appends():
    assert queries_reducer(["a"], ["b"]) == ["a", "b"]
    assert queries_reducer([], ["b"]) == ["b"]


def test_chat_history_reducer_ignores_echo():
    t = ChatTurn(
        id="1",
        text="hi",
        author=None,
        in_reply_to="plan_approval",
        topic="t",
        typed=True,
    )
    assert history_reducer([t], [t]) == [t]


def test_chat_history_reducer_appends_new_turns():
    t1 = ChatTurn(
        id="1",
        text="hi",
        author=None,
        in_reply_to="plan_approval",
        topic="t",
        typed=True,
    )
    t2 = ChatTurn(
        id="2",
        text="more",
        author="Ann",
        in_reply_to="finished",
        topic="t",
        typed=True,
    )
    assert history_reducer([t1], [t1, t2]) == [t1, t2]
    assert history_reducer(None, [t1]) == [t1]


def test_research_limit_adds_bonus():
    p = RunParams()
    assert research_limit({}, p) == 3
    assert research_limit({"max_cycles_bonus": 2}, p) == 5


def test_run_params_defaults():
    p = RunParams()
    assert (p.max_queries, p.max_results, p.max_selected_queries) == (3, 2, 3)
    assert (p.query_researchers, p.max_cycles, p.doc_relevance_cutoff) == (3, 3, 0.5)
    assert (p.max_feedback_cycles, p.word_target, p.max_doc_chars) == (2, 2000, 12000)
    assert "Output well structured markdown" in p.instructions


def test_docs_reducer_none_resets():
    a = _doc("https://a.example")
    assert docs_reducer([a], None) == []
    assert docs_reducer(None, None) == []
