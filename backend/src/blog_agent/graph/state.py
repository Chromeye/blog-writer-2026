"""Graph state, reducers and the pending-question shape."""

from typing import Annotated, Literal, NotRequired, TypedDict

from blog_agent.research.types import ResearchDoc


def queries_reducer(left: list[str] | None, right: list[str] | None) -> list[str]:
    if right is None:  # explicit reset signal
        return []
    return (left or []) + right


def docs_reducer(
    left: list[ResearchDoc] | None, right: list[ResearchDoc] | None
) -> list[ResearchDoc]:
    """Append only docs whose URL we haven't seen (kills subgraph echo and repeats).

    None is an explicit reset signal, as in `queries_reducer`.
    """
    if right is None:
        return []
    left = left or []
    seen = {d["url"] for d in left}
    out = list(left)
    for d in right:
        if d["url"] not in seen:
            seen.add(d["url"])
            out.append(d)
    return out


class ChatTurn(TypedDict):
    id: str
    text: str
    author: str | None
    in_reply_to: str  # the question kind it answered
    topic: str  # the article topic when the reply was given
    typed: bool  # the editor typed text (not only pressed a button)


def history_reducer(
    left: list[ChatTurn] | None, right: list[ChatTurn] | None
) -> list[ChatTurn]:
    """Append turns whose id is not already present."""
    out = list(left or [])
    seen = {t["id"] for t in out}
    for t in right or []:
        if t["id"] not in seen:
            seen.add(t["id"])
            out.append(t)
    return out


class Option(TypedDict):
    id: str
    label: str
    primary: NotRequired[bool]
    needs_text: NotRequired[bool]


class Source(TypedDict):
    title: str
    url: str
    score: float


GateKind = Literal[
    "plan_approval",
    "no_queries",
    "no_relevant_results",
    "all_walled",
    "max_cycles",
    "empty_output",
    "validator_empty",
    "finished",
]


class PendingQuestion(TypedDict):
    kind: GateKind
    stage: int
    message: str
    options: list[Option]
    details: dict
    retry_node: NotRequired[str]


class CommonState(TypedDict, total=False):
    user_topic: str
    company: str
    result_docs: Annotated[list[ResearchDoc], docs_reducer]
    article_plan: str
    final_article: str
    additional_questions: list[str]
    selected_queries: list[str]
    research_round: int
    max_cycles_bonus: int
    relevance_cutoff_override: float | None
    chat_history: Annotated[list[ChatTurn], history_reducer]
    pending: PendingQuestion | None
    thinking_off_once: bool


class ResearcherState(CommonState, total=False):
    queries: Annotated[list[str], queries_reducer]
    # Writer/validator keys the parent graph passes through its subgraphs.
    feedback_cycles: int
    reached_max_feedbacks: bool
    last_validator_feedback: str
    # The last real validator feedback. Kept after a pass, "Finish as is" and the start
    # of an edit pass (unlike last_validator_feedback); only Change topic clears it.
    kept_validator_feedback: str
    human_feedback: str
    edit_only: bool
    force_plan: bool
    force_write: bool
    plan_draft: int
    plan_feedback: str


class WriterState(CommonState, total=False):
    plan_feedback: str
    plan_draft: int
    force_plan: bool
    force_write: bool  # "Write with what we have": write without asking for research


class ValidatorState(CommonState, total=False):
    feedback: str
    feedback_cycles: int
    reached_max_feedbacks: bool
    last_validator_feedback: str
    # The last real validator feedback. Kept after a pass, "Finish as is" and the start
    # of an edit pass (unlike last_validator_feedback); only Change topic clears it.
    kept_validator_feedback: str
    human_feedback: str
    edit_only: bool


def research_limit(state: CommonState | dict, params) -> int:
    return params.max_cycles + state.get("max_cycles_bonus", 0)
