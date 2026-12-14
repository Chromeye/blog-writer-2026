"""Main-graph nodes: the appraiser, the finished gate and the main gate's handlers.

Ported from the prototype (cell 19, appraiser). Out of research rounds becomes
a question; the finished node keeps the thread open for human feedback passes.
Nodes that can ask route with Command; the graph must not add fixed out-edges for them.
"""

from langgraph.runtime import Runtime
from langgraph.types import Command

from blog_agent.graph.context import RunContext
from blog_agent.graph.hitl import (
    AGENT_REVIEW,
    CHANGE_TOPIC,
    FEEDBACK,
    FINISHED_OPTIONS,
    MAX_CYCLES_OPTIONS,
    ONE_MORE_ROUND,
    WRITE_ANYWAY,
    Handler,
    HumanChoice,
    empty_output_handlers,
    question,
)
from blog_agent.graph.nodes.research import (
    MAIN_GATE,
    MAIN_SEARCH,
    START_RESEARCH,
    change_topic,
    no_queries_handlers,
    search_failure_handlers,
)
from blog_agent.graph.state import GateKind, research_limit

RESEARCH_STAGE = 1
FINISHED_STAGE = 6

# Node names, as the graph builder registers them.
WRITER_GRAPH = "writer_graph"
APPRAISER = "appraiser"
GRAPH_VALIDATOR = "graph_validator"
FINISHED = "finished"

MAX_CYCLES_MESSAGE = (
    "I've used all {rounds} research rounds and still don't have enough material "
    "for an article."
)
FINISHED_MESSAGE = (
    "The article is completed. Tell me what to change and I'll revise it."
)


async def appraiser(state: dict, runtime: Runtime[RunContext]) -> Command:
    """After the writer: validate the article, research more, or ask the human."""
    if state.get("final_article"):
        return Command(goto=GRAPH_VALIDATOR)

    rounds = state.get("research_round", 1)
    questions = state.get("additional_questions") or []
    if rounds >= research_limit(state, runtime.context.params):
        pending = question(
            "max_cycles",
            RESEARCH_STAGE,
            MAX_CYCLES_MESSAGE.format(rounds=rounds),
            MAX_CYCLES_OPTIONS,
            details={"rounds": rounds, "questions": list(questions)},
        )
        return Command(goto=MAIN_GATE, update={"pending": pending})
    if questions:
        return Command(goto=START_RESEARCH, update={"research_round": rounds + 1})
    raise ValueError("No article and no additional queries")


async def finished(state: dict) -> Command:
    """Mark the article completed and wait for human feedback (stage 6)."""
    pending = question(
        "finished",
        FINISHED_STAGE,
        FINISHED_MESSAGE,
        FINISHED_OPTIONS,
        details={
            "reached_max_feedbacks": state.get("reached_max_feedbacks", False),
            "last_validator_feedback": state.get("last_validator_feedback", ""),
        },
    )
    return Command(goto=MAIN_GATE, update={"pending": pending})


def main_gate_handlers() -> dict[GateKind, Handler]:
    def max_cycles(state: dict, choice: HumanChoice, ctx: RunContext) -> Command | None:
        if choice.option == WRITE_ANYWAY:
            return Command(
                goto=WRITER_GRAPH, update={"force_plan": True, "force_write": True}
            )
        if choice.option == ONE_MORE_ROUND:
            return Command(
                goto=START_RESEARCH,
                update={
                    "max_cycles_bonus": state.get("max_cycles_bonus", 0) + 1,
                    "research_round": state.get("research_round", 1) + 1,
                },
            )
        if choice.option == CHANGE_TOPIC:
            return change_topic(choice.text, in_subgraph=False)
        return None

    def finished_reply(
        state: dict, choice: HumanChoice, ctx: RunContext
    ) -> Command | None:
        if choice.option == FEEDBACK:
            # One rewrite, then completed again; the agent's last feedback is kept as is.
            return Command(
                goto=GRAPH_VALIDATOR,
                update={"human_feedback": choice.text, "edit_only": True},
            )
        if choice.option == AGENT_REVIEW:
            # Each agent review gets the full number of validator rounds.
            return Command(
                goto=GRAPH_VALIDATOR,
                update={
                    "feedback_cycles": 0,
                    "reached_max_feedbacks": False,
                    "last_validator_feedback": "",
                    "edit_only": False,
                },
            )
        return None

    return {
        **no_queries_handlers(),
        **search_failure_handlers(MAIN_SEARCH, in_subgraph=False),
        "max_cycles": max_cycles,
        **empty_output_handlers(),
        "finished": finished_reply,
    }
