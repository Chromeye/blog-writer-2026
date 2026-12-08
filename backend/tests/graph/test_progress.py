from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from blog_agent.graph.progress import report


def test_report_is_noop_outside_graph():
    report("x", a=1)


async def test_report_emits_custom_event_inside_graph():
    class S(TypedDict):
        n: int

    def node(state: S) -> dict:
        report("stage", name="research", round=2)
        return {"n": 1}

    g = StateGraph(S)
    g.add_node("a", node)
    g.add_edge(START, "a")
    g.add_edge("a", END)
    app = g.compile()
    events = [e async for e in app.astream({"n": 0}, stream_mode="custom")]
    assert events == [{"kind": "stage", "name": "research", "round": 2}]
