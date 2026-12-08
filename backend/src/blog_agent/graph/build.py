"""Assemble the main graph and its writer and validator subgraphs (design §5).

Nodes that return a Command get no fixed out-edge: LangGraph follows both a
fixed edge and a Command goto, so the node would run two successors.
"""

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from blog_agent.graph.context import RunContext
from blog_agent.graph.hitl import make_gate
from blog_agent.graph.nodes.main import (
    APPRAISER,
    FINISHED,
    GRAPH_VALIDATOR,
    WRITER_GRAPH,
    appraiser,
    finished,
    main_gate_handlers,
)
from blog_agent.graph.nodes.research import (
    MAIN_GATE,
    MAIN_SEARCH,
    QUERY_SELECT,
    SERIES_QUERIES,
    START_RESEARCH,
    WRITER_SEARCH,
    make_searcher,
    query_select,
    series_queries,
    start_query_search,
    start_research,
)
from blog_agent.graph.nodes.validator import (
    VALIDATOR,
    VALIDATOR_GATE,
    WRITE_WITH_FEEDBACK,
    validator,
    validator_gate_handlers,
    validator_start,
    write_with_feedback,
)
from blog_agent.graph.nodes.writer import (
    ANALYSER,
    DEEP_RESEARCHER,
    WRITE,
    WRITE_CHECK,
    WRITER_GATE,
    analyser,
    deep_researcher,
    write,
    write_check,
    writer_gate_handlers,
    writer_start,
)
from blog_agent.graph.state import ResearcherState, ValidatorState, WriterState


def _writer_subgraph() -> CompiledStateGraph:
    w = StateGraph(WriterState, context_schema=RunContext)
    w.add_node(ANALYSER, analyser)
    w.add_node(WRITER_GATE, make_gate(WRITER_GATE, writer_gate_handlers()))
    w.add_node(DEEP_RESEARCHER, deep_researcher)
    w.add_node(WRITER_SEARCH, make_searcher(WRITER_GATE, ANALYSER))
    w.add_node(WRITE_CHECK, write_check)
    w.add_node(WRITE, write)
    w.add_conditional_edges(START, writer_start, [ANALYSER, WRITE])
    return w.compile()


def _validator_subgraph() -> CompiledStateGraph:
    v = StateGraph(ValidatorState, context_schema=RunContext)
    v.add_node(VALIDATOR, validator)
    v.add_node(WRITE_WITH_FEEDBACK, write_with_feedback)
    v.add_node(VALIDATOR_GATE, make_gate(VALIDATOR_GATE, validator_gate_handlers()))
    v.add_conditional_edges(START, validator_start, [WRITE_WITH_FEEDBACK, VALIDATOR])
    return v.compile()


def _writer_node(writer: CompiledStateGraph):
    """The writer subgraph as a node that routes to the appraiser with a Command.

    Not a subgraph node with a fixed edge to the appraiser: when the writer gate
    sends a Command.PARENT (change topic → start_research), LangGraph runs that
    command and the fixed edge too, so the appraiser would run as well. A
    Command.PARENT raised inside passes through here unchanged.
    """

    async def writer_graph(state: dict, config: RunnableConfig) -> Command:
        out = await writer.ainvoke(state, config)
        return Command(goto=APPRAISER, update=out)

    return writer_graph


def build_graph(checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph:
    g = StateGraph(ResearcherState, context_schema=RunContext)
    g.add_node(START_RESEARCH, start_research)
    g.add_node(SERIES_QUERIES, series_queries)
    g.add_node(QUERY_SELECT, query_select)
    g.add_node(MAIN_SEARCH, make_searcher(MAIN_GATE, WRITER_GRAPH))
    g.add_node(WRITER_GRAPH, _writer_node(_writer_subgraph()))
    g.add_node(APPRAISER, appraiser)
    g.add_node(GRAPH_VALIDATOR, _validator_subgraph())
    g.add_node(FINISHED, finished)
    g.add_node(MAIN_GATE, make_gate(MAIN_GATE, main_gate_handlers()))

    g.add_edge(START, START_RESEARCH)
    g.add_conditional_edges(START_RESEARCH, start_query_search, [SERIES_QUERIES])
    g.add_edge(SERIES_QUERIES, QUERY_SELECT)
    # A fixed edge is safe only because the validator subgraph never uses Command.PARENT.
    g.add_edge(GRAPH_VALIDATOR, FINISHED)
    return g.compile(checkpointer=checkpointer)
