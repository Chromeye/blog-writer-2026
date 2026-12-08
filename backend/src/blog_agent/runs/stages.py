"""The six UI stages and how graph nodes and questions map onto them."""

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
