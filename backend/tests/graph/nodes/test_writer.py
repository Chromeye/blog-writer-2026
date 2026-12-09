import pytest
from langgraph.graph import END
from langgraph.runtime import Runtime
from langgraph.types import Command

from blog_agent.graph.context import RunContext, RunParams
from blog_agent.graph.hitl import (
    APPROVE,
    CHANGE_TOPIC,
    EMPTY_OUTPUT_OPTIONS,
    FEEDBACK,
    PLAN_OPTIONS,
    RETRY,
    RETRY_NO_THINKING,
    HumanChoice,
    question,
)
from blog_agent.graph.nodes.writer import (
    WRITER_GATE,
    analyser,
    deep_researcher,
    write,
    write_check,
    writer_gate_handlers,
    writer_start,
)
from blog_agent.graph.prompts import (
    ArticlePlan,
    DocAnalysis,
    ResearchQueries,
    format_tone_samples,
)
from blog_agent.llm.types import EmptyLLMOutput
from blog_agent.research.types import ResearchDoc
from blog_agent.tone import ToneSample
from tests.fakes import FakeLLM, chat_turn, make_ctx, ok

DOC = ResearchDoc(
    title="Doc one",
    url="https://a.example/1",
    content="summary",
    score=0.9,
    published_date=None,
    raw="Body of the first source.",
    raw_source="farm",
    farm_status="ok",
)


def state(**kw) -> dict:
    base = {"user_topic": "AI video", "company": "streameye", "result_docs": [DOC]}
    base.update(kw)
    return base


def rt(**overrides) -> Runtime[RunContext]:
    return Runtime(context=make_ctx(**overrides))


def user_prompt(llm: FakeLLM, i: int = -1) -> str:
    return llm.calls[i][2][-1]["content"]


def system_prompt(llm: FakeLLM, i: int = -1) -> str:
    return llm.calls[i][2][0]["content"]


def plan(text: str = "P") -> object:
    return ok(parsed=ArticlePlan(has_enough_material=True, plan=text))


def asks(*questions: str) -> object:
    return ok(parsed=ArticlePlan(has_enough_material=False, questions=list(questions)))


# --- analyser -----------------------------------------------------------------------


async def test_analyser_plan_goes_to_approval():
    llm = FakeLLM({"analyser": [plan("P")]})
    cmd = await analyser(state(), rt(llm=llm))
    assert cmd.goto == WRITER_GATE == "writer_gate"
    pending = cmd.update["pending"]
    assert pending["kind"] == "plan_approval" and pending["stage"] == 2
    assert (
        pending["message"] == "Here is the plan. Approve it, or tell me what to change."
    )
    assert [o["id"] for o in pending["options"]] == [o["id"] for o in PLAN_OPTIONS]
    assert pending["details"] == {
        "plan": "P",
        "draft": 1,
        "sources": 1,
        "word_target": 2000,
    }
    assert cmd.update["article_plan"] == "P"
    assert cmd.update["plan_draft"] == 1
    assert cmd.update["plan_feedback"] == ""
    assert cmd.update["force_plan"] is False
    assert cmd.update["thinking_off_once"] is False


async def test_analyser_prompt_inputs():
    llm = FakeLLM({"analyser": [plan()]})
    hist = [chat_turn("mention pricing")]
    ctx = make_ctx(llm=llm, params=RunParams(word_target=1500, max_doc_chars=10))
    await analyser(state(chat_history=hist), Runtime(context=ctx))
    role, thinking, _ = llm.calls[0]
    assert role == "analyser" and thinking is None
    assert "fits within 1500 words" in system_prompt(llm)
    user = user_prompt(llm)
    assert "AI video" in user and "https://a.example/1" in user
    assert "Body of th" in user and "Body of the" not in user  # max_doc_chars cap
    assert "- mention pricing" in user


async def test_analyser_revises_with_feedback():
    llm = FakeLLM({"analyser": [plan("P2")]})
    cmd = await analyser(
        state(article_plan="P1", plan_feedback="shorter", plan_draft=1), rt(llm=llm)
    )
    user = user_prompt(llm)
    assert "<previous_plan>\nP1\n</previous_plan>" in user
    assert "shorter" in user
    assert cmd.update["plan_draft"] == 2
    assert cmd.update["pending"]["details"]["draft"] == 2
    assert cmd.update["plan_feedback"] == ""


async def test_analyser_questions_go_to_deep_research():
    llm = FakeLLM({"analyser": [asks("q1", "q2")]})
    cmd = await analyser(state(research_round=1), rt(llm=llm))
    assert cmd.goto == "deep_researcher"
    assert cmd.update["additional_questions"] == ["q1", "q2"]
    assert cmd.update["thinking_off_once"] is False
    assert "pending" not in cmd.update


async def test_analyser_questions_clear_plan_without_feedback():
    llm = FakeLLM({"analyser": [asks("q")]})
    cmd = await analyser(state(article_plan="OLD"), rt(llm=llm))
    assert cmd.goto == "deep_researcher" and cmd.update["article_plan"] == ""


async def test_analyser_questions_during_revision_keep_plan():
    llm = FakeLLM({"analyser": [asks("q")]})
    cmd = await analyser(
        state(article_plan="P1", plan_feedback="add pricing"), rt(llm=llm)
    )
    assert cmd.goto == "deep_researcher"
    assert "article_plan" not in cmd.update
    # The next pass still sees the previous plan next to the feedback.
    llm2 = FakeLLM({"analyser": [plan("P2")]})
    await analyser(
        state(article_plan="P1", plan_feedback="add pricing", **cmd.update),
        rt(llm=llm2),
    )
    user = user_prompt(llm2)
    assert "<previous_plan>\nP1\n</previous_plan>" in user and "add pricing" in user


async def test_analyser_stops_researching_at_round_limit():
    llm = FakeLLM({"analyser": [asks("q")]})
    cmd = await analyser(state(research_round=3), rt(llm=llm))
    assert cmd.goto == END and cmd.update["additional_questions"] == ["q"]


async def test_analyser_round_limit_includes_bonus():
    llm = FakeLLM({"analyser": [asks("q")]})
    cmd = await analyser(state(research_round=3, max_cycles_bonus=1), rt(llm=llm))
    assert cmd.goto == "deep_researcher"


async def test_analyser_force_plan_prompt():
    llm = FakeLLM({"analyser": [plan()]})
    cmd = await analyser(state(force_plan=True), rt(llm=llm))
    assert "Questions are not allowed" in system_prompt(llm)
    assert cmd.update["force_plan"] is False


async def test_analyser_without_force_plan_allows_questions():
    llm = FakeLLM({"analyser": [plan()]})
    await analyser(state(), rt(llm=llm))
    assert "Questions are not allowed" not in system_prompt(llm)


async def test_analyser_empty_output_asks():
    llm = FakeLLM({"analyser": [EmptyLLMOutput("analyser")]})
    cmd = await analyser(state(), rt(llm=llm))
    assert cmd.goto == WRITER_GATE
    pending = cmd.update["pending"]
    assert pending["kind"] == "empty_output" and pending["retry_node"] == "analyser"
    assert pending["stage"] == 1
    assert [o["id"] for o in pending["options"]] == [
        o["id"] for o in EMPTY_OUTPUT_OPTIONS
    ]
    assert cmd.update["thinking_off_once"] is False


async def test_analyser_empty_output_during_revision_is_plan_stage():
    llm = FakeLLM({"analyser": [EmptyLLMOutput("analyser")]})
    cmd = await analyser(state(article_plan="P1", plan_feedback="x"), rt(llm=llm))
    assert cmd.update["pending"]["kind"] == "empty_output"
    assert cmd.update["pending"]["stage"] == 2


async def test_analyser_neither_plan_nor_questions_asks():
    llm = FakeLLM({"analyser": [ok(parsed=ArticlePlan(has_enough_material=False))]})
    cmd = await analyser(state(), rt(llm=llm))
    assert cmd.goto == WRITER_GATE
    assert cmd.update["pending"]["kind"] == "empty_output"
    assert cmd.update["pending"]["retry_node"] == "analyser"


async def test_thinking_off_once_respected():
    llm = FakeLLM({"analyser": [plan()]})
    cmd = await analyser(state(thinking_off_once=True), rt(llm=llm))
    assert llm.calls[0][1] is False
    assert cmd.update["thinking_off_once"] is False


async def test_analyser_invariants_raise():
    with pytest.raises(ValueError, match="no downloaded docs"):
        await analyser(state(result_docs=[]), rt())
    with pytest.raises(ValueError, match="User topic is missing"):
        await analyser(state(user_topic=""), rt())


# --- deep_researcher ------------------------------------------------------------------


async def test_deep_researcher_increments_round(monkeypatch):
    events = []
    monkeypatch.setattr(
        "blog_agent.graph.nodes.writer.report",
        lambda kind, **d: events.append((kind, d)),
    )
    llm = FakeLLM({"query_gen": [ok(parsed=ResearchQueries(queries=["a", " ", "b"]))]})
    cmd = await deep_researcher(
        state(additional_questions=["why?"], research_round=1), rt(llm=llm)
    )
    assert cmd.goto == "additional_search"
    assert cmd.update == {
        "selected_queries": ["a", "b"],
        "research_round": 2,
        "thinking_off_once": False,
    }
    assert events == [("research_round", {"round": 2})]
    assert llm.calls[0][0] == "query_gen" and llm.calls[0][1] is None
    assert "why?" in user_prompt(llm)


async def test_deep_researcher_thinking_off_once():
    llm = FakeLLM({"query_gen": [ok(parsed=ResearchQueries(queries=["a"]))]})
    cmd = await deep_researcher(
        state(additional_questions=["q"], thinking_off_once=True), rt(llm=llm)
    )
    assert llm.calls[0][1] is False
    assert cmd.goto == "additional_search" and cmd.update["thinking_off_once"] is False


async def test_deep_researcher_empty_output_asks():
    llm = FakeLLM({"query_gen": [EmptyLLMOutput("query_gen")]})
    cmd = await deep_researcher(
        state(additional_questions=["q"], thinking_off_once=True), rt(llm=llm)
    )
    assert isinstance(cmd, Command) and cmd.goto == WRITER_GATE
    assert cmd.update["pending"]["kind"] == "empty_output"
    assert cmd.update["pending"]["retry_node"] == "deep_researcher"
    assert cmd.update["thinking_off_once"] is False


async def test_deep_researcher_without_questions_raises():
    with pytest.raises(ValueError, match="no additional questions"):
        await deep_researcher(state(additional_questions=[]), rt())


@pytest.mark.parametrize("queries", [[], ["  "]])
async def test_deep_researcher_no_queries_asks_like_empty_output(queries):
    """No usable queries is a model-output dead end, not a code error."""
    llm = FakeLLM({"query_gen": [ok(parsed=ResearchQueries(queries=queries))]})
    cmd = await deep_researcher(
        state(additional_questions=["q"], thinking_off_once=True), rt(llm=llm)
    )
    assert cmd.goto == WRITER_GATE
    pending = cmd.update["pending"]
    assert pending["kind"] == "empty_output"
    assert pending["retry_node"] == "deep_researcher"
    assert pending["options"] == EMPTY_OUTPUT_OPTIONS
    assert cmd.update["thinking_off_once"] is False


# --- write_check ------------------------------------------------------------------------


async def test_write_check_write_goes_to_write():
    llm = FakeLLM({"analyser": [ok(parsed=DocAnalysis(verdict="write"))]})
    cmd = await write_check(state(article_plan="P"), rt(llm=llm))
    assert cmd.goto == "write" and cmd.update["thinking_off_once"] is False
    user = user_prompt(llm)
    assert "<plan>P</plan>" in user and "https://a.example/1" in user


async def test_write_check_research_ends_with_questions():
    llm = FakeLLM(
        {"analyser": [ok(parsed=DocAnalysis(verdict="research", questions=["q"]))]}
    )
    cmd = await write_check(state(article_plan="P"), rt(llm=llm))
    assert cmd.goto == END and cmd.update["additional_questions"] == ["q"]


async def test_write_check_empty_output_asks():
    llm = FakeLLM({"analyser": [EmptyLLMOutput("analyser")]})
    cmd = await write_check(
        state(article_plan="P", thinking_off_once=True), rt(llm=llm)
    )
    assert llm.calls[0][1] is False
    assert cmd.goto == WRITER_GATE
    assert cmd.update["pending"]["kind"] == "empty_output"
    assert cmd.update["pending"]["retry_node"] == "write_check"
    assert cmd.update["thinking_off_once"] is False


async def test_write_check_force_write_skips_the_model():
    llm = FakeLLM({})
    cmd = await write_check(state(article_plan="P", force_write=True), rt(llm=llm))
    assert cmd.goto == "write"
    assert llm.calls == []


def test_writer_start_routes():
    assert writer_start(state()) == "analyser"
    assert writer_start(state(article_plan="P")) == "analyser"
    assert writer_start(state(force_write=True)) == "analyser"
    assert writer_start(state(force_write=True, article_plan="P")) == "write"
    revising = state(force_write=True, article_plan="P", plan_feedback="shorter")
    assert writer_start(revising) == "analyser"


async def test_write_check_invariants_raise():
    with pytest.raises(ValueError, match="no plan supplied"):
        await write_check(state(article_plan=""), rt())
    llm = FakeLLM({"analyser": [ok(parsed=DocAnalysis(verdict="research"))]})
    with pytest.raises(ValueError, match="Research requested, but no additional"):
        await write_check(state(article_plan="P"), rt(llm=llm))


# --- write ----------------------------------------------------------------------------


class FakeTone:
    def __init__(self, samples: list[ToneSample]) -> None:
        self.samples = samples
        self.calls: list[str] = []

    def sample(self, company: str, k: int = 5, rng=None) -> list[ToneSample]:
        self.calls.append(company)
        return self.samples


async def test_write_uses_company_tone():
    samples = [ToneSample("Old post", "Old body."), ToneSample("Other", "More.")]
    tone = FakeTone(samples)
    llm = FakeLLM({"writer": [ok("ARTICLE")]})
    hist = [chat_turn("keep it light")]
    cmd = await write(
        state(article_plan="P", chat_history=hist), rt(llm=llm, tone=tone)
    )
    assert cmd.goto == END
    assert cmd.update == {
        "final_article": "ARTICLE",
        "thinking_off_once": False,
        "force_write": False,
    }
    assert tone.calls == ["streameye"]
    role, thinking, _ = llm.calls[0]
    assert role == "writer" and thinking is None
    user = user_prompt(llm)
    assert format_tone_samples(samples) in user
    assert "<plan>P</plan>" in user and "https://a.example/1" in user
    assert "- keep it light" in user
    assert "Cite sources with numbered markers" in system_prompt(llm)  # instructions


async def test_write_empty_output_asks():
    llm = FakeLLM({"writer": [EmptyLLMOutput("writer")]})
    cmd = await write(
        state(article_plan="P", thinking_off_once=True), rt(llm=llm, tone=FakeTone([]))
    )
    assert llm.calls[0][1] is False
    assert cmd.goto == WRITER_GATE
    assert cmd.update["pending"]["kind"] == "empty_output"
    assert cmd.update["pending"]["stage"] == 3
    assert cmd.update["pending"]["retry_node"] == "write"
    assert cmd.update["thinking_off_once"] is False


# --- writer gate handlers -----------------------------------------------------------------


def test_writer_gate_handler_kinds():
    assert set(writer_gate_handlers()) == {
        "plan_approval",
        "empty_output",
        "no_relevant_results",
        "all_walled",
    }


def test_plan_approval_handler():
    h = writer_gate_handlers()["plan_approval"]
    cmd = h({}, HumanChoice(APPROVE, None), make_ctx())
    assert cmd.goto == "write_check" and not cmd.update
    cmd = h({}, HumanChoice(FEEDBACK, "make it shorter"), make_ctx())
    assert cmd.goto == "analyser" and cmd.update == {"plan_feedback": "make it shorter"}
    assert h({}, HumanChoice(RETRY, None), make_ctx()) is None


def test_writer_empty_output_handler_retries_node():
    h = writer_gate_handlers()["empty_output"]
    s = {
        "pending": question(
            "empty_output", 1, "m", EMPTY_OUTPUT_OPTIONS, retry_node="analyser"
        )
    }
    assert h(s, HumanChoice(RETRY, None), make_ctx()).goto == "analyser"
    cmd = h(s, HumanChoice(RETRY_NO_THINKING, None), make_ctx())
    assert cmd.goto == "analyser" and cmd.update == {"thinking_off_once": True}


def test_writer_search_failures_retry_additional_search():
    handlers = writer_gate_handlers()
    cmd = handlers["all_walled"]({}, HumanChoice(RETRY, None), make_ctx())
    assert cmd.goto == "additional_search"
    cmd = handlers["no_relevant_results"](
        {}, HumanChoice(CHANGE_TOPIC, "t2"), make_ctx()
    )
    assert cmd.graph == Command.PARENT and cmd.goto == "start_research"
