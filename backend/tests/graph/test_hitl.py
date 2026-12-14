import uuid

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from blog_agent.graph.hitl import (
    AGENT_REVIEW,
    ALL_WALLED_OPTIONS,
    APPROVE,
    CANCEL,
    CHANGE_TOPIC,
    EMPTY_OUTPUT_OPTIONS,
    FEEDBACK,
    FINISH,
    FINISHED_OPTIONS,
    LOWER_CUTOFF,
    MAX_CYCLES_OPTIONS,
    NO_QUERIES_OPTIONS,
    NO_RELEVANT_OPTIONS,
    NO_REPLY,
    ONE_MORE_ROUND,
    OVERRIDE,
    PLAN_OPTIONS,
    RETRY,
    RETRY_NO_THINKING,
    VALIDATOR_EMPTY_OPTIONS,
    WRITE_ANYWAY,
    HumanChoice,
    RunCancelled,
    current_question,
    empty_output_handlers,
    make_gate,
    question,
    resolve_reply,
)
from blog_agent.graph.prompts import RoutedReply
from blog_agent.graph.state import CommonState
from blog_agent.llm.types import EmptyLLMOutput
from tests.fakes import FakeLLM, make_ctx, ok

MESSAGE = "Only 1 of 14 results was above the relevance cutoff."


# --- option lists and question() ---------------------------------------------


def _ids(opts):
    return [o["id"] for o in opts]


def _labels(opts):
    return [o["label"] for o in opts]


def test_option_id_constants_are_lowercase_names():
    import blog_agent.graph.hitl as h

    for name in [
        "APPROVE",
        "CANCEL",
        "CHANGE_TOPIC",
        "RETRY",
        "RETRY_NO_THINKING",
        "LOWER_CUTOFF",
        "WRITE_ANYWAY",
        "ONE_MORE_ROUND",
        "OVERRIDE",
        "FINISH",
        "FEEDBACK",
    ]:
        assert getattr(h, name) == name.lower()


def test_option_lists_follow_the_product_table():
    assert _ids(PLAN_OPTIONS) == [APPROVE]
    assert PLAN_OPTIONS[0].get("primary") is True
    assert _labels(NO_QUERIES_OPTIONS) == ["Change topic and retry", "Retry", "Cancel"]
    assert _ids(NO_QUERIES_OPTIONS) == [CHANGE_TOPIC, RETRY, CANCEL]
    assert _labels(NO_RELEVANT_OPTIONS) == [
        "Change topic and retry",
        "Retry",
        "Lower the relevance cutoff and retry",
        "Cancel",
    ]
    assert _ids(NO_RELEVANT_OPTIONS) == [CHANGE_TOPIC, RETRY, LOWER_CUTOFF, CANCEL]
    assert _labels(ALL_WALLED_OPTIONS) == ["Change topic and retry", "Retry", "Cancel"]
    assert _ids(ALL_WALLED_OPTIONS) == [CHANGE_TOPIC, RETRY, CANCEL]
    assert _labels(MAX_CYCLES_OPTIONS) == [
        "Write with what we have",
        "One more research round",
        "Change topic",
        "Cancel",
    ]
    assert _ids(MAX_CYCLES_OPTIONS) == [
        WRITE_ANYWAY,
        ONE_MORE_ROUND,
        CHANGE_TOPIC,
        CANCEL,
    ]
    assert _labels(EMPTY_OUTPUT_OPTIONS) == [
        "Retry",
        "Retry without thinking",
        "Cancel",
    ]
    assert _ids(EMPTY_OUTPUT_OPTIONS) == [RETRY, RETRY_NO_THINKING, CANCEL]
    assert _labels(VALIDATOR_EMPTY_OPTIONS) == [
        "Retry without thinking",
        "Override",
        "Finish the article as is",
    ]
    assert _ids(VALIDATOR_EMPTY_OPTIONS) == [RETRY_NO_THINKING, OVERRIDE, FINISH]


def test_failure_lists_flags():
    for opts in [
        NO_QUERIES_OPTIONS,
        NO_RELEVANT_OPTIONS,
        ALL_WALLED_OPTIONS,
        MAX_CYCLES_OPTIONS,
        EMPTY_OUTPUT_OPTIONS,
        VALIDATOR_EMPTY_OPTIONS,
    ]:
        assert opts[0].get("primary") is True
        assert not any(o.get("primary") for o in opts[1:])
        for o in opts:
            assert bool(o.get("needs_text")) == (o["id"] in (CHANGE_TOPIC, OVERRIDE))


def test_question_builds_pending_question():
    q = question("no_relevant_results", 1, MESSAGE, NO_RELEVANT_OPTIONS)
    assert q == {
        "kind": "no_relevant_results",
        "stage": 1,
        "message": MESSAGE,
        "options": NO_RELEVANT_OPTIONS,
        "details": {},
    }
    q["options"][0]["label"] = "mutated"
    assert NO_RELEVANT_OPTIONS[0]["label"] == "Change topic and retry"


def test_question_with_details_and_retry_node():
    q = question(
        "empty_output",
        3,
        "m",
        EMPTY_OUTPUT_OPTIONS,
        details={"a": 1},
        retry_node="write",
    )
    assert q["details"] == {"a": 1}
    assert q["retry_node"] == "write"


# --- resolve_reply -----------------------------------------------------------


def _q(options=NO_RELEVANT_OPTIONS):
    return question("no_relevant_results", 1, MESSAGE, options)


async def test_resolve_known_option_wins_and_keeps_text():
    llm = FakeLLM({})
    got = await resolve_reply(
        {"option": "change_topic", "text": "AI in retail"}, _q(), llm
    )
    assert got == HumanChoice(CHANGE_TOPIC, "AI in retail")
    assert llm.calls == []


async def test_resolve_text_without_options_is_feedback():
    llm = FakeLLM({})
    q = question("finished", 6, "Done.", [])
    got = await resolve_reply({"text": "shorter intro please"}, q, llm)
    assert got == HumanChoice(FEEDBACK, "shorter intro please")
    assert llm.calls == []


async def test_finished_text_is_feedback_without_router():
    llm = FakeLLM({})
    q = question("finished", 6, "Done.", FINISHED_OPTIONS)
    got = await resolve_reply({"text": "review it with the agent"}, q, llm)
    assert got == HumanChoice(FEEDBACK, "review it with the agent")
    assert llm.calls == []


async def test_finished_agent_review_button():
    llm = FakeLLM({})
    q = question("finished", 6, "Done.", FINISHED_OPTIONS)
    got = await resolve_reply({"option": "agent_review"}, q, llm)
    assert got == HumanChoice(AGENT_REVIEW, None)
    assert _ids(FINISHED_OPTIONS) == ["agent_review"]
    assert _labels(FINISHED_OPTIONS) == ["Review with the agent"]


async def test_old_finished_question_accepts_agent_review():
    # Articles finished before 2026-12-14 hold a finished question with no options.
    llm = FakeLLM({})
    q = question("finished", 6, "Done.", [])
    got = await resolve_reply({"option": "agent_review"}, q, llm)
    assert got == HumanChoice(AGENT_REVIEW, None)


def test_current_question_gives_old_finished_the_review_option():
    old = question("finished", 6, "Done.", [], details={"reached_max_feedbacks": True})
    new = current_question(old)
    assert new["options"] == FINISHED_OPTIONS
    assert new["details"] == {"reached_max_feedbacks": True}
    assert old["options"] == []  # not changed in place
    other = question("plan_approval", 2, "Plan.", PLAN_OPTIONS)
    assert current_question(other) == other


async def test_resolve_text_routed_by_model():
    llm = FakeLLM({"router": [ok(parsed=RoutedReply(option="lower_cutoff"))]})
    got = await resolve_reply({"text": "be less picky"}, _q(), llm)
    assert got == HumanChoice(LOWER_CUTOFF, "be less picky")
    role, _thinking, messages = llm.calls[0]
    assert role == "router"
    assert "be less picky" in messages[-1]["content"]
    assert "lower_cutoff" in messages[-1]["content"]


async def test_resolve_router_may_answer_feedback():
    llm = FakeLLM({"router": [ok(parsed=RoutedReply(option="feedback"))]})
    q = question("plan_approval", 2, "Here is the plan.", PLAN_OPTIONS)
    got = await resolve_reply({"text": "add a section on pricing"}, q, llm)
    assert got == HumanChoice(FEEDBACK, "add a section on pricing")


async def test_resolve_unknown_option_falls_back_to_router():
    llm = FakeLLM({"router": [ok(parsed=RoutedReply(option="retry"))]})
    got = await resolve_reply({"option": "banana", "text": "again"}, _q(), llm)
    assert got == HumanChoice(RETRY, "again")


async def test_resolve_unknown_option_without_text_is_none():
    llm = FakeLLM({})
    assert await resolve_reply({"option": "banana"}, _q(), llm) is None
    assert await resolve_reply({}, _q(), llm) is None
    assert await resolve_reply({"text": "   "}, _q(), llm) is None
    assert llm.calls == []


async def test_resolve_routed_needs_text_option_uses_extracted_text():
    routed = RoutedReply(option="change_topic", text="  AI in retail ")
    llm = FakeLLM({"router": [ok(parsed=routed)]})
    got = await resolve_reply(
        {"text": "can we switch the topic to AI in retail?"}, _q(), llm
    )
    assert got == HumanChoice(CHANGE_TOPIC, "AI in retail")


async def test_resolve_routed_needs_text_option_without_text_is_none():
    for extracted in [None, "   "]:
        routed = RoutedReply(option="change_topic", text=extracted)
        llm = FakeLLM({"router": [ok(parsed=routed)]})
        assert (
            await resolve_reply({"text": "can we change the topic?"}, _q(), llm) is None
        )


async def test_resolve_routed_plain_option_keeps_full_reply_text():
    routed = RoutedReply(option="retry", text="ignored")
    llm = FakeLLM({"router": [ok(parsed=routed)]})
    got = await resolve_reply({"text": "just try again"}, _q(), llm)
    assert got == HumanChoice(RETRY, "just try again")


async def test_resolve_router_answer_not_allowed_is_none():
    llm = FakeLLM({"router": [ok(parsed=RoutedReply(option="banana"))]})
    assert await resolve_reply({"text": "hmm"}, _q(), llm) is None


async def test_resolve_router_without_parsed_output_is_none():
    llm = FakeLLM({"router": [ok(text="retry")]})
    assert await resolve_reply({"text": "hmm"}, _q(), llm) is None


async def test_resolve_router_failure_is_none():
    llm = FakeLLM({"router": [EmptyLLMOutput("router")]})
    assert await resolve_reply({"text": "hmm"}, _q(), llm) is None


# --- gate inside a graph -------------------------------------------------------


def _retry(state, choice, ctx):
    if choice.option == RETRY:
        return Command(goto="retried")
    if choice.option == CHANGE_TOPIC:
        return Command(goto="changed", update={"user_topic": choice.text})
    return None  # FEEDBACK and anything else: re-ask


def build(
    handlers=None,
    kind="no_relevant_results",
    message=MESSAGE,
    options=NO_RELEVANT_OPTIONS,
):
    def ask(state):
        return Command(
            goto="gate",
            update={"pending": question(kind, 1, message, options)},
        )

    g = StateGraph(CommonState)
    g.add_node("ask", ask)
    g.add_node("gate", make_gate("gate", handlers or {"no_relevant_results": _retry}))
    g.add_node("retried", lambda s: {"final_article": "retried"})
    g.add_node("changed", lambda s: {"final_article": "changed"})
    g.add_edge(START, "ask")
    g.add_edge("retried", END)
    g.add_edge("changed", END)
    return g.compile(checkpointer=InMemorySaver())


def _cfg():
    return {"configurable": {"thread_id": uuid.uuid4().hex}}


async def test_gate_interrupts_with_payload():
    g, cfg, ctx = build(), _cfg(), make_ctx()
    out = await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    value = out["__interrupt__"][0].value
    assert value == question("no_relevant_results", 1, MESSAGE, NO_RELEVANT_OPTIONS)


async def test_button_reply_routes():
    g, cfg, ctx = build(), _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(Command(resume={"option": "retry"}), cfg, context=ctx)
    assert out["final_article"] == "retried"
    assert out["pending"] is None
    assert "__interrupt__" not in out


async def test_handler_update_is_kept():
    g, cfg, ctx = build(), _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(
        Command(resume={"option": "change_topic", "text": "AI in retail"}),
        cfg,
        context=ctx,
    )
    assert out["final_article"] == "changed"
    assert out["user_topic"] == "AI in retail"
    assert out["pending"] is None


async def test_free_text_routed_by_model():
    g, cfg = build(), _cfg()
    ctx = make_ctx(llm=FakeLLM({"router": [ok(parsed=RoutedReply(option="retry"))]}))
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(Command(resume={"text": "just try again"}), cfg, context=ctx)
    assert out["final_article"] == "retried"
    assert ctx.llm.calls[0][0] == "router"


async def test_gate_reasks_when_text_required():
    g, cfg, ctx = build(), _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(Command(resume={"option": "change_topic"}), cfg, context=ctx)
    value = out["__interrupt__"][0].value
    assert value["message"] == "I need a bit more: " + MESSAGE
    assert value["kind"] == "no_relevant_results"
    assert value["options"] == NO_RELEVANT_OPTIONS
    assert "final_article" not in out


async def test_reask_does_not_stack_prefix():
    g, cfg, ctx = build(), _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    await g.ainvoke(Command(resume={"option": "change_topic"}), cfg, context=ctx)
    out = await g.ainvoke(Command(resume={"option": "change_topic"}), cfg, context=ctx)
    assert out["__interrupt__"][0].value["message"] == "I need a bit more: " + MESSAGE
    # and the re-asked question still works
    out = await g.ainvoke(
        Command(resume={"option": "change_topic", "text": "new"}), cfg, context=ctx
    )
    assert out["final_article"] == "changed"
    assert len(out["chat_history"]) == 3


async def test_unroutable_text_reasks():
    g, cfg = build(), _cfg()
    ctx = make_ctx(llm=FakeLLM({"router": [ok(parsed=RoutedReply(option="banana"))]}))
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(Command(resume={"text": "what now"}), cfg, context=ctx)
    assert out["__interrupt__"][0].value["message"].startswith("I need a bit more")
    assert out["chat_history"][-1]["text"] == "what now"


async def test_router_failure_reasks():
    g, cfg = build(), _cfg()
    ctx = make_ctx(llm=FakeLLM({"router": [EmptyLLMOutput("router")]}))
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(Command(resume={"text": "what now"}), cfg, context=ctx)
    assert out["__interrupt__"][0].value["message"].startswith("I need a bit more")


async def test_handler_returning_none_reasks():
    g, cfg = build(), _cfg()
    ctx = make_ctx(llm=FakeLLM({"router": [ok(parsed=RoutedReply(option="feedback"))]}))
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(Command(resume={"text": "nice weather"}), cfg, context=ctx)
    assert out["__interrupt__"][0].value["message"].startswith("I need a bit more")


@pytest.mark.parametrize("reply", [NO_REPLY, {"text": "  "}, {}])
async def test_no_reply_asks_the_same_question_again(reply):
    """A resume without an answer (e.g. continuing after a failure) just re-asks."""
    g, cfg, ctx = build(), _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(Command(resume=reply), cfg, context=ctx)
    assert out["__interrupt__"][0].value == question(
        "no_relevant_results", 1, MESSAGE, NO_RELEVANT_OPTIONS
    )
    assert out.get("chat_history", []) == []
    assert ctx.llm.calls == []


async def test_cancel_raises():
    g, cfg, ctx = build(), _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    with pytest.raises(RunCancelled):
        await g.ainvoke(Command(resume={"option": "cancel"}), cfg, context=ctx)


async def test_cancel_wins_even_when_not_offered():
    called = []

    def handler(state, choice, ctx):
        called.append(choice)
        return Command(goto="retried")

    g = build(
        handlers={"plan_approval": handler}, kind="plan_approval", options=PLAN_OPTIONS
    )
    cfg, ctx = _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    with pytest.raises(RunCancelled):
        await g.ainvoke(Command(resume={"option": "cancel"}), cfg, context=ctx)
    assert called == []
    assert ctx.llm.calls == []


async def test_missing_handler_is_an_error():
    g, cfg, ctx = build(handlers={"all_walled": _retry}), _cfg(), make_ctx()
    with pytest.raises(ValueError, match="no_relevant_results"):
        await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)


async def test_reply_recorded_in_history():
    g, cfg = build(), _cfg()
    ctx = make_ctx(llm=FakeLLM({"router": [ok(parsed=RoutedReply(option="retry"))]}))
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(
        Command(resume={"text": "just try again", "author": "Ana"}), cfg, context=ctx
    )
    turn = out["chat_history"][-1]
    assert turn["text"] == "just try again"
    assert turn["author"] == "Ana"
    assert turn["in_reply_to"] == "no_relevant_results"
    assert len(turn["id"]) == 32
    assert turn["topic"] == "t"
    assert turn["typed"] is True


async def test_button_reply_recorded_with_option_label():
    g, cfg, ctx = build(), _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(Command(resume={"option": "retry"}), cfg, context=ctx)
    turn = out["chat_history"][-1]
    assert turn["text"] == "Retry"
    assert turn["author"] is None
    assert turn["typed"] is False
    assert turn["topic"] == "t"


async def test_button_with_text_is_a_typed_turn():
    g, cfg, ctx = build(), _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(
        Command(resume={"option": "change_topic", "text": "AI in retail"}),
        cfg,
        context=ctx,
    )
    turn = out["chat_history"][-1]
    assert (turn["text"], turn["typed"]) == ("AI in retail", True)
    assert turn["topic"] == "t"  # the topic the reply was given under


async def test_handler_receives_state_choice_and_context():
    seen = {}

    def handler(state, choice, ctx):
        seen.update(topic=state["user_topic"], choice=choice, ctx=ctx)
        return Command(goto="retried")

    g, cfg, ctx = build(handlers={"no_relevant_results": handler}), _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    await g.ainvoke(Command(resume={"option": "retry", "text": "go"}), cfg, context=ctx)
    assert seen == {"topic": "t", "choice": HumanChoice(RETRY, "go"), "ctx": ctx}


async def test_handler_command_is_not_mutated():
    cmd = Command(goto="retried", update={"selected_queries": ["q"]})
    g = build(handlers={"no_relevant_results": lambda s, c, x: cmd})
    cfg, ctx = _cfg(), make_ctx()
    await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    out = await g.ainvoke(Command(resume={"option": "retry"}), cfg, context=ctx)
    assert out["selected_queries"] == ["q"]
    assert out["pending"] is None
    assert cmd.update == {"selected_queries": ["q"]}


# --- gate inside a subgraph, handler jumping to the parent ------------------


def _to_parent(state, choice, ctx):
    return Command(
        graph=Command.PARENT, goto="restarted", update={"user_topic": choice.text}
    )


def build_two_level():

    sub = StateGraph(CommonState)
    sub.add_node("sub_gate", make_gate("sub_gate", {"max_cycles": _to_parent}))
    sub.add_node("sub_after", lambda s: {"final_article": "subgraph continued"})
    sub.add_edge(START, "sub_gate")
    sub.add_edge("sub_after", END)

    def ask(state):
        return {
            "pending": question("max_cycles", 1, "Out of rounds.", MAX_CYCLES_OPTIONS)
        }

    parent = StateGraph(CommonState)
    parent.add_node("ask", ask)
    parent.add_node("sub", sub.compile())
    parent.add_node("restarted", lambda s: {"final_article": "restarted"})
    parent.add_edge(START, "ask")
    parent.add_edge("ask", "sub")
    parent.add_edge("sub", END)
    parent.add_edge("restarted", END)
    return parent.compile(checkpointer=InMemorySaver())


async def test_parent_handler_from_subgraph_gate():
    g, cfg, ctx = build_two_level(), _cfg(), make_ctx()
    out = await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    assert out["__interrupt__"][0].value["kind"] == "max_cycles"
    out = await g.ainvoke(
        Command(resume={"option": "change_topic", "text": "AI in retail"}),
        cfg,
        context=ctx,
    )
    assert out["final_article"] == "restarted"
    assert out["user_topic"] == "AI in retail"
    assert out["pending"] is None
    assert out["chat_history"][-1]["text"] == "AI in retail"
    assert out["chat_history"][-1]["in_reply_to"] == "max_cycles"


async def test_parent_handler_keeps_reask_turns_from_subgraph():
    g, cfg, ctx = build_two_level(), _cfg(), make_ctx()
    hi = {"id": "hi", "text": "hi", "author": None, "in_reply_to": "plan_approval"}
    await g.ainvoke({"user_topic": "t", "chat_history": [hi]}, cfg, context=ctx)
    out = await g.ainvoke(Command(resume={"option": "change_topic"}), cfg, context=ctx)
    assert out["__interrupt__"][0].value["message"].startswith("I need a bit more")
    out = await g.ainvoke(
        Command(resume={"option": "change_topic", "text": "AI in retail"}),
        cfg,
        context=ctx,
    )
    assert out["final_article"] == "restarted"
    assert [t["text"] for t in out["chat_history"]] == [
        "hi",
        "Change topic",
        "AI in retail",
    ]
    assert [t["in_reply_to"] for t in out["chat_history"][1:]] == [
        "max_cycles",
        "max_cycles",
    ]
    assert len({t["id"] for t in out["chat_history"]}) == 3


# --- shared empty-output handler ----------------------------------------------------


def test_empty_output_handlers_retry_the_failed_node():
    h = empty_output_handlers()["empty_output"]
    state = {
        "pending": question(
            "empty_output", 3, "m", EMPTY_OUTPUT_OPTIONS, retry_node="write"
        )
    }
    cmd = h(state, HumanChoice(RETRY, None), make_ctx())
    assert cmd.goto == "write" and not cmd.update
    cmd = h(state, HumanChoice(RETRY_NO_THINKING, None), make_ctx())
    assert cmd.goto == "write" and cmd.update == {"thinking_off_once": True}
    assert h(state, HumanChoice(FEEDBACK, "hm"), make_ctx()) is None
    assert set(empty_output_handlers()) == {"empty_output"}
