import pytest
from langgraph.graph import END
from langgraph.runtime import Runtime

from blog_agent.graph.context import RunContext
from blog_agent.graph.hitl import (
    EMPTY_OUTPUT_OPTIONS,
    FEEDBACK,
    FINISH,
    OVERRIDE,
    RETRY,
    RETRY_NO_THINKING,
    VALIDATOR_EMPTY_OPTIONS,
    HumanChoice,
    question,
)
from blog_agent.graph.nodes.validator import (
    VALIDATOR_GATE,
    validator,
    validator_gate_handlers,
    validator_start,
    write_with_feedback,
)
from blog_agent.llm.types import EmptyLLMOutput
from blog_agent.research.types import ResearchDoc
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


def vstate(**kw) -> dict:
    base = {
        "user_topic": "AI video",
        "article_plan": "PLAN",
        "final_article": "DRAFT",
        "result_docs": [DOC],
    }
    base.update(kw)
    return base


def rt(**overrides) -> Runtime[RunContext]:
    return Runtime(context=make_ctx(**overrides))


def user_prompt(llm: FakeLLM, i: int = -1) -> str:
    return llm.calls[i][2][-1]["content"]


# --- validator ----------------------------------------------------------------------


async def test_validator_pass_ends():
    llm = FakeLLM({"validator": [ok("  _PASS_\n")]})
    cmd = await validator(vstate(), rt(llm=llm))
    assert cmd.goto == END
    assert cmd.update == {
        "reached_max_feedbacks": False,
        "last_validator_feedback": "",
        "thinking_off_once": False,
    }
    role, thinking, _ = llm.calls[0]
    assert role == "validator" and thinking is None
    user = user_prompt(llm)
    assert (
        "PLAN" in user
        and "DRAFT" in user
        and "Cite sources with numbered markers" in user
    )


async def test_validator_feedback_goes_to_editor():
    llm = FakeLLM({"validator": [ok("- add a link")]})
    cmd = await validator(vstate(feedback_cycles=0), rt(llm=llm))
    assert cmd.goto == "write_with_feedback"
    assert cmd.update["feedback"] == "- add a link"
    assert cmd.update["feedback_cycles"] == 1
    assert cmd.update["last_validator_feedback"] == "- add a link"
    assert cmd.update["kept_validator_feedback"] == "- add a link"
    assert cmd.update["thinking_off_once"] is False


async def test_validator_max_cycles_keeps_last_feedback():
    llm = FakeLLM({"validator": [ok("- fix link")]})
    cmd = await validator(vstate(feedback_cycles=2), rt(llm=llm))
    assert cmd.goto == END and cmd.update["reached_max_feedbacks"]
    assert cmd.update["last_validator_feedback"] == "- fix link"
    assert cmd.update["kept_validator_feedback"] == "- fix link"


async def test_validator_reports_cycle(monkeypatch):
    events = []
    monkeypatch.setattr(
        "blog_agent.graph.nodes.validator.report",
        lambda kind, **d: events.append((kind, d)),
    )
    llm = FakeLLM({"validator": [ok("_PASS_")]})
    await validator(vstate(feedback_cycles=1), rt(llm=llm))
    assert events == [("validator_cycle", {"cycle": 2, "of": 3})]


async def test_validator_reports_last_pass_within_total(monkeypatch):
    events = []
    monkeypatch.setattr(
        "blog_agent.graph.nodes.validator.report",
        lambda kind, **d: events.append((kind, d)),
    )
    llm = FakeLLM({"validator": [ok("- still wrong")]})
    await validator(vstate(feedback_cycles=2), rt(llm=llm))
    assert events == [("validator_cycle", {"cycle": 3, "of": 3})]


async def test_validator_empty_asks_human():
    llm = FakeLLM({"validator": [EmptyLLMOutput("validator")]})
    cmd = await validator(
        vstate(last_validator_feedback="- older", thinking_off_once=True), rt(llm=llm)
    )
    assert llm.calls[0][1] is False
    assert cmd.goto == VALIDATOR_GATE == "validator_gate"
    pending = cmd.update["pending"]
    assert pending["kind"] == "validator_empty" and pending["stage"] == 5
    assert [o["id"] for o in pending["options"]] == [
        o["id"] for o in VALIDATOR_EMPTY_OPTIONS
    ]
    assert pending["details"] == {"draft": "DRAFT", "feedback": "- older"}
    assert cmd.update["thinking_off_once"] is False


async def test_validator_invariant_raises():
    with pytest.raises(ValueError, match="Both article and plan are required"):
        await validator(vstate(final_article=""), rt())


# --- write_with_feedback ---------------------------------------------------------------


async def test_write_with_feedback_applies_reviewer_feedback():
    llm = FakeLLM({"writer": [ok("NEW")]})
    hist = [chat_turn("no jargon")]
    cmd = await write_with_feedback(
        vstate(feedback="- add a link", chat_history=hist), rt(llm=llm)
    )
    assert cmd.goto == "validator"
    assert cmd.update == {
        "final_article": "NEW",
        "feedback": "",
        "human_feedback": "",
        "thinking_off_once": False,
    }
    role, thinking, _ = llm.calls[0]
    assert role == "writer" and thinking is None
    user = user_prompt(llm)
    assert "<feedback>\nReviewer feedback:\n- add a link\n</feedback>" in user
    assert "Editor feedback:" not in user
    assert "DRAFT" in user and "PLAN" in user and "https://a.example/1" in user
    assert "- no jargon" in user


async def test_write_with_feedback_merges_human_first():
    llm = FakeLLM({"writer": [ok("NEW")]})
    await write_with_feedback(
        vstate(feedback="- add a link", human_feedback="shorter intro"), rt(llm=llm)
    )
    user = user_prompt(llm)
    assert "Editor feedback:\nshorter intro\n\nReviewer feedback:\n- add a link" in user


async def test_write_with_feedback_empty_output_asks():
    llm = FakeLLM({"writer": [EmptyLLMOutput("writer")]})
    cmd = await write_with_feedback(
        vstate(human_feedback="x", thinking_off_once=True), rt(llm=llm)
    )
    assert llm.calls[0][1] is False
    assert cmd.goto == VALIDATOR_GATE
    pending = cmd.update["pending"]
    assert pending["kind"] == "empty_output"
    assert pending["retry_node"] == "write_with_feedback"
    assert [o["id"] for o in pending["options"]] == [
        o["id"] for o in EMPTY_OUTPUT_OPTIONS
    ]
    assert cmd.update["thinking_off_once"] is False


async def test_write_with_feedback_edit_only_ends_after_one_rewrite(monkeypatch):
    events = []
    monkeypatch.setattr(
        "blog_agent.graph.nodes.validator.report",
        lambda kind, **d: events.append((kind, d)),
    )
    llm = FakeLLM({"writer": [ok("NEW")]})
    cmd = await write_with_feedback(
        vstate(human_feedback="shorter", edit_only=True), rt(llm=llm)
    )
    assert cmd.goto == END
    assert cmd.update == {
        "final_article": "NEW",
        "feedback": "",
        "human_feedback": "",
        "edit_only": False,
        "thinking_off_once": False,
    }
    assert events == [("applying_feedback", {})]


async def test_write_with_feedback_edit_only_failure_keeps_flag():
    llm = FakeLLM({"writer": [EmptyLLMOutput("writer")]})
    cmd = await write_with_feedback(
        vstate(human_feedback="x", edit_only=True), rt(llm=llm)
    )
    assert cmd.goto == VALIDATOR_GATE
    assert "edit_only" not in cmd.update


async def test_write_with_feedback_without_feedback_raises():
    with pytest.raises(ValueError, match="There should be feedback"):
        await write_with_feedback(vstate(), rt())


async def test_write_with_feedback_without_article_raises():
    with pytest.raises(ValueError, match="Both article and plan are required"):
        await write_with_feedback(vstate(article_plan="", feedback="f"), rt())


# --- routing ------------------------------------------------------------------------------


def test_validator_start():
    assert validator_start({"human_feedback": "x"}) == "write_with_feedback"
    assert validator_start({"human_feedback": ""}) == "validator"
    assert validator_start({}) == "validator"


def test_validator_gate_handler_kinds():
    assert set(validator_gate_handlers()) == {"validator_empty", "empty_output"}


def test_validator_empty_handler():
    h = validator_gate_handlers()["validator_empty"]
    cmd = h({}, HumanChoice(RETRY_NO_THINKING, None), make_ctx())
    assert cmd.goto == "validator" and cmd.update == {"thinking_off_once": True}
    cmd = h({}, HumanChoice(OVERRIDE, "cut the intro"), make_ctx())
    assert cmd.goto == "write_with_feedback"
    assert cmd.update == {"human_feedback": "cut the intro"}
    cmd = h({}, HumanChoice(FINISH, None), make_ctx())
    assert cmd.goto == END
    assert cmd.update == {"reached_max_feedbacks": False, "last_validator_feedback": ""}
    assert h({}, HumanChoice(FEEDBACK, "hm"), make_ctx()) is None


def test_validator_empty_output_handler_retries_editor():
    h = validator_gate_handlers()["empty_output"]
    s = {
        "pending": question(
            "empty_output",
            4,
            "m",
            EMPTY_OUTPUT_OPTIONS,
            retry_node="write_with_feedback",
        )
    }
    assert h(s, HumanChoice(RETRY, None), make_ctx()).goto == "write_with_feedback"
    cmd = h(s, HumanChoice(RETRY_NO_THINKING, None), make_ctx())
    assert cmd.goto == "write_with_feedback"
    assert cmd.update == {"thinking_off_once": True}
