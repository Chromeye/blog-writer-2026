"""Find the checkpoint to revert an article to its last finished version.

A revert runs the compiled graph once with input `None` and the config returned by
`finished_checkpoint`. LangGraph then time-travels: it drops the replies stored on
that checkpoint, forks a new head, and re-runs only the main gate, which asks the
`finished` question again with no model call. This relies on four LangGraph
behaviours, pinned by `tests/graph/test_revert_behaviour.py` and listed in
`docs/upgrading-langgraph.md`.

Never pass the returned config to a `Command(resume=...)`: with a `checkpoint_id`
LangGraph replays the old reply and drops the new text. The only call that takes
this config is a run with graph input `None`: `graph.astream(None, config, ...)` (the
run manager) or `graph.ainvoke(None, config, ...)` (the behaviour test).
"""

from uuid import UUID

from langgraph.graph.state import CompiledStateGraph


async def finished_checkpoint(
    graph: CompiledStateGraph, article_id: UUID
) -> dict | None:
    """The config of the newest checkpoint where `finished` was pending, or None.

    None means the thread never reached the finished question.
    """
    history = graph.aget_state_history({"configurable": {"thread_id": str(article_id)}})
    async for snapshot in history:
        if (
            snapshot.interrupts
            and snapshot.interrupts[0].value.get("kind") == "finished"
        ):
            return snapshot.config
    return None
