"""The six UI stages and how graph nodes and questions map onto them."""

from langgraph.types import StateSnapshot

from blog_agent.graph.nodes.main import FINISHED
from blog_agent.graph.nodes.research import (
    MAIN_SEARCH,
    QUERY_SELECT,
    SERIES_QUERIES,
    START_RESEARCH,
    WRITER_SEARCH,
)
from blog_agent.graph.nodes.validator import VALIDATOR, WRITE_WITH_FEEDBACK
from blog_agent.graph.nodes.writer import ANALYSER, DEEP_RESEARCHER, WRITE, WRITE_CHECK
from blog_agent.graph.state import PendingQuestion

STAGES: tuple[str, ...] = (
    "Researching topic",
    "Approve plan",
    "Writing the article",
    "Feeding back (agent)",
    "Feedback by agent",
    "Finished article",
)

# Gates, the appraiser and the subgraph wrapper nodes are missing on purpose:
# they keep whatever stage is current.
_NODE_STAGE: dict[str, int] = {
    START_RESEARCH: 1,
    SERIES_QUERIES: 1,
    QUERY_SELECT: 1,
    MAIN_SEARCH: 1,
    DEEP_RESEARCHER: 1,
    WRITER_SEARCH: 1,
    ANALYSER: 1,
    WRITE_CHECK: 3,
    WRITE: 3,
    VALIDATOR: 4,
    WRITE_WITH_FEEDBACK: 4,
    FINISHED: 6,
}


def stage_for_node(node: str) -> int | None:
    """The stage a node's work belongs to, or None to keep the current stage."""
    return _NODE_STAGE.get(node)


def stage_for_question(q: PendingQuestion) -> int:
    return q["stage"]


# Progress events arrive while their node is still running, before its update does.
EVENT_STAGE: dict[str, int] = {
    "sources_found": 1,
    "research_round": 1,
    "validator_cycle": 4,
    "applying_feedback": 4,
}


def snapshot_stage(snapshot: StateSnapshot) -> int | None:
    """The stage of the node due to run next, looking inside subgraphs first."""
    for task in snapshot.tasks:
        if isinstance(task.state, StateSnapshot):
            inner = snapshot_stage(task.state)
            if inner is not None:
                return inner
        stage = stage_for_node(task.name)
        if stage is not None:
            return stage
    return None


def has_failed_task(snapshot: StateSnapshot) -> bool:
    """Whether a task, in this graph or a subgraph, stopped with an error."""
    return any(
        task.error is not None
        or (isinstance(task.state, StateSnapshot) and has_failed_task(task.state))
        for task in snapshot.tasks
    )


def merged_values(snapshot: StateSnapshot) -> dict:
    """The snapshot's values overlaid with those of any paused subgraph (innermost wins)."""
    values = dict(snapshot.values)
    for task in snapshot.tasks:
        if isinstance(task.state, StateSnapshot):
            values.update(merged_values(task.state))
    return values


def progress_text(event: dict) -> str | None:
    match event.get("kind"):
        case "llm_usage":
            return None  # recorded as a cost row, not a progress line
        case "sources_found":
            n = event["count"]
            return (
                f"Found {n} source{'' if n == 1 else 's'} "
                f"({event['tavily_fallbacks']} from search-result text)."
            )
        case "research_round":
            return f"Researching, round {event['round']}."
        case "llm_retry":
            return (
                f"The {event['role']} model gave no usable output "
                f"({event['reason']}); retrying without thinking."
            )
        case "validator_cycle":
            return f"Reviewer pass {event['cycle']} of up to {event['of']}."
        case "applying_feedback":
            return "Applying your feedback."
    return f"{event}"
