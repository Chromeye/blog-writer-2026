import inspect
import os
import uuid

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START
from langgraph.types import Command

from blog_agent.graph.build import build_graph
from blog_agent.graph.context import RunParams
from blog_agent.graph.hitl import (
    AGENT_REVIEW,
    CHANGE_TOPIC,
    FEEDBACK,
    FINISHED_OPTIONS,
    MAX_CYCLES_OPTIONS,
    ONE_MORE_ROUND,
    RETRY,
    RETRY_NO_THINKING,
    WRITE_ANYWAY,
    HumanChoice,
    RunCancelled,
    question,
)
from blog_agent.graph.nodes.main import appraiser, finished, main_gate_handlers
from blog_agent.graph.prompts import DocAnalysis, RoutedReply
from blog_agent.llm.types import EmptyLLMOutput
from blog_agent.persistence import open_checkpointer
from tests.fakes import (
    WRITE_VERDICT,
    FakeLLM,
    FakeSearch,
    FlakySearch,
    asks,
    gen,
    good_hit,
    make_ctx,
    make_hit,
    ok,
    plan,
    script,
    sel,
)

TOPIC = "AI video"
INPUT = {"user_topic": TOPIC, "company": "streameye"}


def ctx_for(llm_script: dict, hits=None, **kw):
    return make_ctx(
        llm=FakeLLM(llm_script),
        search=FakeSearch(hits if hits is not None else [[good_hit()]]),
        **kw,
    )


def cfg():
    return {"configurable": {"thread_id": uuid.uuid4().hex}}


def kind(out) -> str:
    return out["__interrupt__"][0].value["kind"]


def calls(ctx, role):
    return [c for c in ctx.llm.calls if c[0] == role]


def prompt_text(call) -> str:
    return "\n".join(m["content"] for m in call[2])


async def resume(g, c, ctx, **reply):
    return await g.ainvoke(Command(resume=reply), c, context=ctx)


# --- end to end ------------------------------------------------------------------


async def test_happy_path_pauses_for_plan_then_finishes():
    g, c, ctx = build_graph(InMemorySaver()), cfg(), ctx_for(script())
    out = await g.ainvoke(INPUT, c, context=ctx)
    assert kind(out) == "plan_approval"
    assert out["__interrupt__"][0].value["details"]["plan"] == "PLAN"
    out = await resume(g, c, ctx, option="approve")
    assert kind(out) == "finished"
    assert out["final_article"] == "ARTICLE"
    value = out["__interrupt__"][0].value
    assert value["stage"] == 6
    assert value["options"] == FINISHED_OPTIONS
    assert value["details"] == {
        "reached_max_feedbacks": False,
        "last_validator_feedback": "",
    }
    assert [c[0] for c in ctx.llm.calls].count("validator") == 1


async def test_human_feedback_pass_rewrites_once():
    llm_script = script(
        writer=[ok("ARTICLE"), ok("ARTICLE 2"), ok("ARTICLE 3"), ok("ARTICLE 4")],
        validator=[ok("fb1"), ok("fb2")],
    )
    ctx = ctx_for(llm_script, params=RunParams(max_feedback_cycles=1))
    g, c = build_graph(InMemorySaver()), cfg()
    await g.ainvoke(INPUT, c, context=ctx)
    out = await resume(g, c, ctx, option="approve")
    # First pass: fb1 → rewrite → fb2 at the limit → completed with the last feedback.
    stopped = {"reached_max_feedbacks": True, "last_validator_feedback": "fb2"}
    assert kind(out) == "finished"
    assert out["__interrupt__"][0].value["details"] == stopped
    assert out["final_article"] == "ARTICLE 2"

    out = await resume(g, c, ctx, text="make it shorter")
    assert kind(out) == "finished"
    writer_calls = calls(ctx, "writer")
    assert len(writer_calls) == 3
    assert "make it shorter" in prompt_text(writer_calls[2])
    assert "ARTICLE 2" in prompt_text(writer_calls[2])
    # One rewrite, no agent review: the agent's last feedback is still unapplied.
    assert len(calls(ctx, "validator")) == 2
    assert out["final_article"] == "ARTICLE 3"
    assert out["edit_only"] is False
    assert out["human_feedback"] == ""
    assert out["kept_validator_feedback"] == "fb2"
    value = out["__interrupt__"][0].value
    assert value["details"] == stopped
    assert value["options"] == FINISHED_OPTIONS

    # A second pass edits the latest article, again without the agent.
    out = await resume(g, c, ctx, text="add a quote")
    assert kind(out) == "finished"
    assert "ARTICLE 3" in prompt_text(calls(ctx, "writer")[3])
    assert len(calls(ctx, "validator")) == 2
    assert out["final_article"] == "ARTICLE 4"
    assert [(t["text"], t["in_reply_to"]) for t in out["chat_history"]] == [
        ("Approve plan", "plan_approval"),
        ("make it shorter", "finished"),
        ("add a quote", "finished"),
    ]


async def test_agent_review_runs_full_loop():
    llm_script = script(
        writer=[ok("ARTICLE"), ok("ARTICLE 2"), ok("ARTICLE 3"), ok("ARTICLE 4")],
        validator=[ok("fb1"), ok("fb2"), ok("fb3"), ok("_PASS_")],
    )
    ctx = ctx_for(llm_script, params=RunParams(max_feedback_cycles=1))
    g, c = build_graph(InMemorySaver()), cfg()
    await g.ainvoke(INPUT, c, context=ctx)
    out = await resume(g, c, ctx, option="approve")
    assert out["feedback_cycles"] == 1
    out = await resume(g, c, ctx, text="no jargon")
    assert len(calls(ctx, "validator")) == 2

    out = await resume(g, c, ctx, option="agent_review")
    assert kind(out) == "finished"
    # The counter was reset: fb3 → rewrite → pass.
    assert len(calls(ctx, "validator")) == 4
    assert out["final_article"] == "ARTICLE 4"
    assert out["__interrupt__"][0].value["details"] == {
        "reached_max_feedbacks": False,
        "last_validator_feedback": "",
    }
    # The writer sees the editor's notes and the precedence rule; the reviewer doesn't.
    rewrite = prompt_text(calls(ctx, "writer")[-1])
    assert "fb3" in rewrite and "- no jargon" in rewrite
    assert "The editor's requests take precedence" in rewrite
    for call in calls(ctx, "validator"):
        assert "no jargon" not in prompt_text(call)
    history = [(t["text"], t["typed"]) for t in out["chat_history"]]
    assert history[-1] == ("Review with the agent", False)


async def test_override_still_validates():
    llm_script = script(
        writer=[ok("ARTICLE"), ok("ARTICLE 2")],
        validator=[EmptyLLMOutput("validator"), ok("_PASS_")],
    )
    g, c, ctx = build_graph(InMemorySaver()), cfg(), ctx_for(llm_script)
    await g.ainvoke(INPUT, c, context=ctx)
    out = await resume(g, c, ctx, option="approve")
    assert kind(out) == "validator_empty"
    out = await resume(g, c, ctx, option="override", text="cut the intro")
    assert kind(out) == "finished"
    assert len(calls(ctx, "validator")) == 2
    assert out["final_article"] == "ARTICLE 2"


async def test_edit_only_retry_ends_after_rewrite():
    llm_script = script(writer=[ok("ARTICLE"), EmptyLLMOutput("writer"), ok("ARTICLE 2")])
    g, c, ctx = build_graph(InMemorySaver()), cfg(), ctx_for(llm_script)
    await g.ainvoke(INPUT, c, context=ctx)
    await resume(g, c, ctx, option="approve")
    out = await resume(g, c, ctx, text="shorter")
    assert kind(out) == "empty_output"
    out = await resume(g, c, ctx, option="retry")
    assert kind(out) == "finished"
    assert out["final_article"] == "ARTICLE 2"
    assert len(calls(ctx, "validator")) == 1


async def test_change_topic_restarts_research():
    llm_script = script(
        query_gen=[gen("old")] * 3 + [gen("new")] * 3,
        query_select=[sel("s-old"), sel("s-new")],
    )
    hits = [
        [make_hit("https://a.example/1", 0.1)],
        [good_hit("https://b.example/2")],
    ]
    ctx = ctx_for(llm_script, hits)
    g, c = build_graph(InMemorySaver()), cfg()
    out = await g.ainvoke(INPUT, c, context=ctx)
    assert kind(out) == "no_relevant_results"
    out = await resume(g, c, ctx, option="change_topic", text="new")
    assert kind(out) == "plan_approval"
    assert out["user_topic"] == "new"
    new_gen = calls(ctx, "query_gen")[3:]
    assert len(new_gen) == 3
    assert all("Topic: new" in prompt_text(call) for call in new_gen)
    assert [d["url"] for d in out["result_docs"]] == ["https://b.example/2"]


async def test_change_topic_from_writer_subgraph_restarts_in_parent():
    """A Command.PARENT from the writer gate restarts research, and only that."""
    llm_script = script(
        query_gen=[gen("old")] * 3 + [gen("deep")] + [gen("new")] * 3,
        query_select=[sel("s-old"), sel("s-new")],
        analyser=[asks("what about pricing?"), plan(), WRITE_VERDICT],
    )
    hits = [
        [good_hit("https://a.example/1")],
        [make_hit("https://a.example/low", 0.1)],  # additional_search: below cutoff
        [good_hit("https://b.example/2")],
    ]
    ctx = ctx_for(llm_script, hits)
    g, c = build_graph(InMemorySaver()), cfg()
    out = await g.ainvoke(INPUT, c, context=ctx)
    assert kind(out) == "no_relevant_results"
    state = await g.aget_state(c)
    assert state.tasks[0].name == "writer_graph"

    out = await resume(g, c, ctx, option="change_topic", text="new")
    # No error from the appraiser: it did not run next to start_research.
    assert kind(out) == "plan_approval"
    assert out["user_topic"] == "new"
    assert out["research_round"] == 1
    assert out["additional_questions"] == []
    assert [d["url"] for d in out["result_docs"]] == ["https://b.example/2"]
    new_gen = calls(ctx, "query_gen")[4:]
    assert len(new_gen) == 3
    assert all("Topic: new" in prompt_text(call) for call in new_gen)
    assert out["chat_history"][-1]["text"] == "new"
    assert out["chat_history"][-1]["in_reply_to"] == "no_relevant_results"

    out = await resume(g, c, ctx, option="approve")
    assert kind(out) == "finished"


async def test_chat_notes_follow_the_current_topic():
    """Old-topic feedback and button presses never reach the new topic's prompts."""
    llm_script = script(
        query_gen=[gen("q")] * 6,
        query_select=[sel("s"), sel("s2")],
        router=[ok(parsed=RoutedReply(option="feedback"))] * 2,
        analyser=[
            plan("P1"),
            plan("P1b"),
            ok(parsed=DocAnalysis(verdict="research", questions=["more?"])),
            plan("NEW"),
            plan("NEW b"),
        ],
    )
    hits = [[good_hit()], [good_hit("https://n.example/9")]]
    ctx = ctx_for(llm_script, hits, params=RunParams(max_cycles=1))
    g, c = build_graph(InMemorySaver()), cfg()
    await g.ainvoke(INPUT, c, context=ctx)
    out = await resume(g, c, ctx, text="focus on OLD-TOPIC-DETAIL")
    assert "OLD-TOPIC-DETAIL" in prompt_text(calls(ctx, "analyser")[1])
    out = await resume(g, c, ctx, option="approve")
    assert kind(out) == "max_cycles"
    out = await resume(g, c, ctx, option="change_topic", text="Robots in retail")
    assert kind(out) == "plan_approval"

    new_plan = prompt_text(calls(ctx, "analyser")[-1])
    assert "Robots in retail" in new_plan
    assert "OLD-TOPIC-DETAIL" not in new_plan
    assert "Approve plan" not in new_plan
    assert "Notes from the editor" not in new_plan

    # Typed feedback on the new topic is passed on; the history keeps everything.
    out = await resume(g, c, ctx, text="mention NEW-TOPIC-DETAIL")
    revised = prompt_text(calls(ctx, "analyser")[-1])
    assert "NEW-TOPIC-DETAIL" in revised and "OLD-TOPIC-DETAIL" not in revised
    writer = (await g.aget_state(c, subgraphs=True)).tasks[0].state  # paused there
    history = writer.values["chat_history"]
    assert [(t["text"], t["topic"], t["typed"]) for t in history] == [
        ("focus on OLD-TOPIC-DETAIL", TOPIC, True),
        ("Approve plan", TOPIC, False),
        ("Robots in retail", TOPIC, True),
        ("mention NEW-TOPIC-DETAIL", "Robots in retail", True),
    ]


async def test_button_labels_never_reach_the_writer():
    llm_script = script(writer=[ok("ARTICLE"), ok("ARTICLE 2")])
    llm_script["validator"] = [ok("_PASS_"), ok("_PASS_")]
    g, c, ctx = build_graph(InMemorySaver()), cfg(), ctx_for(llm_script)
    await g.ainvoke(INPUT, c, context=ctx)
    await resume(g, c, ctx, option="approve")
    await resume(g, c, ctx, text="make it shorter")
    first, second = (prompt_text(call) for call in calls(ctx, "writer"))
    assert "Approve plan" not in first + second
    assert "make it shorter" in second


async def test_write_anyway_without_plan_forces_plan_then_writes():
    # No write_check verdict is scripted: after approval it must not call the model.
    llm_script = script(analyser=[asks("q1?"), plan()])
    ctx = ctx_for(llm_script, params=RunParams(max_cycles=1))
    g, c = build_graph(InMemorySaver()), cfg()
    out = await g.ainvoke(INPUT, c, context=ctx)
    assert kind(out) == "max_cycles"
    value = out["__interrupt__"][0].value
    assert value["stage"] == 1
    assert value["options"] == MAX_CYCLES_OPTIONS
    assert value["details"] == {"rounds": 1, "questions": ["q1?"]}
    out = await resume(g, c, ctx, option="write_anyway")
    assert kind(out) == "plan_approval"
    analyser_calls = calls(ctx, "analyser")
    assert "Questions are not allowed" not in prompt_text(analyser_calls[0])
    assert "Questions are not allowed" in prompt_text(analyser_calls[1])
    out = await resume(g, c, ctx, option="approve")
    assert kind(out) == "finished"
    assert out["final_article"] == "ARTICLE"
    assert len(calls(ctx, "analyser")) == 2  # write_check skipped
    # The parent sees the writer subgraph's state once the subgraph has ended.
    assert out["force_plan"] is False
    assert out["force_write"] is False


async def test_write_anyway_with_approved_plan_writes_directly():
    research = ok(parsed=DocAnalysis(verdict="research", questions=["more?"]))
    llm_script = script(analyser=[plan(), research])
    ctx = ctx_for(llm_script, params=RunParams(max_cycles=1))
    g, c = build_graph(InMemorySaver()), cfg()
    out = await g.ainvoke(INPUT, c, context=ctx)
    assert kind(out) == "plan_approval"
    out = await resume(g, c, ctx, option="approve")
    # write_check asked for more research, but the rounds are used up.
    assert kind(out) == "max_cycles"
    assert out["article_plan"] == "PLAN"
    out = await resume(g, c, ctx, option="write_anyway")
    # Straight to write: no second plan approval, no analyser or write_check call.
    assert kind(out) == "finished"
    assert out["final_article"] == "ARTICLE"
    assert len(calls(ctx, "analyser")) == 2
    assert "<plan>PLAN</plan>" in prompt_text(calls(ctx, "writer")[0])
    assert out["force_write"] is False


async def test_one_more_round_runs_another_search_round():
    llm_script = script(
        query_gen=[gen("q")] * 3 + [gen("extra")],
        query_select=[sel("s"), sel("s2")],
        analyser=[asks("q1?"), plan(), WRITE_VERDICT],
    )
    hits = [[good_hit()], [good_hit("https://b.example/2")]]
    ctx = ctx_for(llm_script, hits, params=RunParams(max_cycles=1))
    g, c = build_graph(InMemorySaver()), cfg()
    out = await g.ainvoke(INPUT, c, context=ctx)
    assert kind(out) == "max_cycles"
    out = await resume(g, c, ctx, option="one_more_round")
    assert kind(out) == "plan_approval"
    assert out["max_cycles_bonus"] == 1
    assert out["research_round"] == 2
    # The second round researches the analyser's question.
    assert "q1?" in prompt_text(calls(ctx, "query_gen")[3])
    assert [d["url"] for d in out["result_docs"]] == [
        "https://a.example/1",
        "https://b.example/2",
    ]


async def test_cancel_raises_run_cancelled():
    g, c, ctx = build_graph(InMemorySaver()), cfg(), ctx_for(script())
    await g.ainvoke(INPUT, c, context=ctx)
    with pytest.raises(RunCancelled):
        await resume(g, c, ctx, option="cancel")


async def test_history_not_duplicated_across_subgraphs():
    llm_script = script(
        analyser=[plan("PLAN 1"), plan("PLAN 2"), WRITE_VERDICT],
        router=[ok(parsed=RoutedReply(option="feedback"))],
    )
    g, c, ctx = build_graph(InMemorySaver()), cfg(), ctx_for(llm_script)
    await g.ainvoke(INPUT, c, context=ctx)
    out = await resume(g, c, ctx, text="add a pricing section")
    assert kind(out) == "plan_approval"
    assert out["__interrupt__"][0].value["details"]["plan"] == "PLAN 2"
    out = await resume(g, c, ctx, option="approve")
    assert kind(out) == "finished"
    assert [t["text"] for t in out["chat_history"]] == [
        "add a pricing section",
        "Approve plan",
    ]


async def test_invariant_failure_then_retry_from_checkpoint():
    ctx = make_ctx(llm=FakeLLM(script()), search=FlakySearch([[good_hit()]]))
    g, c = build_graph(InMemorySaver()), cfg()
    with pytest.raises(ValueError, match="boom"):
        await g.ainvoke(INPUT, c, context=ctx)
    out = await g.ainvoke(None, c, context=ctx)
    assert kind(out) == "plan_approval"
    # Query generation and selection were not repeated.
    assert len(calls(ctx, "query_gen")) == 3
    assert len(calls(ctx, "query_select")) == 1


async def test_subgraph_events_are_namespaced_under_writer_graph():
    g, c, ctx = build_graph(InMemorySaver()), cfg(), ctx_for(script())
    namespaces = [
        ns
        async for ns, _chunk in g.astream(
            INPUT, c, context=ctx, subgraphs=True, stream_mode="updates"
        )
    ]
    assert any(ns and ns[0].startswith("writer_graph:") for ns in namespaces)


# --- structure ---------------------------------------------------------------------


def _returns_command(spec) -> bool:
    fn = getattr(spec.runnable, "afunc", None) or getattr(spec.runnable, "func", None)
    return fn is not None and inspect.signature(fn).return_annotation is Command


def _builders():
    g = build_graph()
    subs = dict(g.get_subgraphs())
    return {
        "main": g.builder,
        "writer_graph": subs["writer_graph"].builder,
        "graph_validator": subs["graph_validator"].builder,
    }


def test_graph_shape():
    b = _builders()
    assert set(b["main"].nodes) == {
        "start_research",
        "series_queries",
        "query_select",
        "tavily_searcher",
        "writer_graph",
        "appraiser",
        "graph_validator",
        "finished",
        "main_gate",
    }
    assert set(b["writer_graph"].nodes) == {
        "analyser",
        "writer_gate",
        "deep_researcher",
        "additional_search",
        "write_check",
        "write",
    }
    assert set(b["graph_validator"].nodes) == {
        "validator",
        "write_with_feedback",
        "validator_gate",
    }
    assert b["main"].edges == {
        (START, "start_research"),
        ("series_queries", "query_select"),
        ("graph_validator", "finished"),
    }
    assert b["writer_graph"].edges == set()
    assert set(b["writer_graph"].branches) == {START}
    assert b["graph_validator"].edges == set()
    assert set(b["main"].branches) == {"start_research"}
    assert set(b["graph_validator"].branches) == {START}


def test_no_command_node_has_a_fixed_out_edge():
    for name, builder in _builders().items():
        commanding = {n for n, spec in builder.nodes.items() if _returns_command(spec)}
        assert commanding, name
        for start, _end in builder.edges:
            assert start not in commanding, (name, start)
    main = _builders()["main"]
    assert _returns_command(main.nodes["writer_graph"])
    assert _returns_command(main.nodes["appraiser"])


# --- appraiser, finished and the main gate's handlers ---------------------------------


async def run_appraiser(state, **ctx_kw):
    from langgraph.runtime import Runtime

    return await appraiser(state, Runtime(context=make_ctx(**ctx_kw)))


async def test_appraiser_article_goes_to_validation():
    cmd = await run_appraiser({"final_article": "A", "research_round": 9})
    assert cmd.goto == "graph_validator" and not cmd.update


async def test_appraiser_out_of_rounds_asks():
    state = {"research_round": 3, "additional_questions": ["q?"]}
    cmd = await run_appraiser(state)
    assert cmd.goto == "main_gate"
    assert cmd.update["pending"] == question(
        "max_cycles",
        1,
        cmd.update["pending"]["message"],
        MAX_CYCLES_OPTIONS,
        details={"rounds": 3, "questions": ["q?"]},
    )
    # The bonus round raises the limit.
    cmd = await run_appraiser({**state, "max_cycles_bonus": 1})
    assert cmd.goto == "start_research"


async def test_appraiser_questions_start_another_round():
    cmd = await run_appraiser({"research_round": 1, "additional_questions": ["q?"]})
    assert cmd.goto == "start_research"
    assert cmd.update == {"research_round": 2}


async def test_appraiser_without_article_or_questions_raises():
    with pytest.raises(ValueError, match="No article and no additional queries"):
        await run_appraiser({"research_round": 1})


async def test_finished_asks_for_feedback():
    cmd = await finished(
        {"reached_max_feedbacks": True, "last_validator_feedback": "fb"}
    )
    assert cmd.goto == "main_gate"
    assert cmd.update["pending"] == question(
        "finished",
        6,
        "The article is completed. Tell me what to change and I'll revise it.",
        FINISHED_OPTIONS,
        details={"reached_max_feedbacks": True, "last_validator_feedback": "fb"},
    )
    cmd = await finished({})
    assert cmd.update["pending"]["details"] == {
        "reached_max_feedbacks": False,
        "last_validator_feedback": "",
    }


def test_main_gate_handler_kinds():
    assert set(main_gate_handlers()) == {
        "no_queries",
        "no_relevant_results",
        "all_walled",
        "max_cycles",
        "empty_output",
        "finished",
    }


def test_max_cycles_handler():
    h = main_gate_handlers()["max_cycles"]
    ctx = make_ctx()
    state = {"research_round": 3, "max_cycles_bonus": 1}
    cmd = h(state, HumanChoice(WRITE_ANYWAY, None), ctx)
    assert cmd.goto == "writer_graph"
    assert cmd.update == {"force_plan": True, "force_write": True}
    cmd = h(state, HumanChoice(ONE_MORE_ROUND, None), ctx)
    assert cmd.goto == "start_research"
    assert cmd.update == {"max_cycles_bonus": 2, "research_round": 4}
    cmd = h(state, HumanChoice(CHANGE_TOPIC, "new"), ctx)
    assert cmd.goto == "start_research" and cmd.graph is None
    assert cmd.update["user_topic"] == "new" and cmd.update["result_docs"] is None
    assert h(state, HumanChoice(FEEDBACK, "hm"), ctx) is None


def test_empty_output_handler_retries_query_select():
    h = main_gate_handlers()["empty_output"]
    state = {"pending": {"retry_node": "query_select"}}
    assert h(state, HumanChoice(RETRY, None), make_ctx()).goto == "query_select"
    cmd = h(state, HumanChoice(RETRY_NO_THINKING, None), make_ctx())
    assert cmd.update == {"thinking_off_once": True}


def test_finished_handler():
    h = main_gate_handlers()["finished"]
    cmd = h({}, HumanChoice(FEEDBACK, "shorter"), make_ctx())
    assert cmd.goto == "graph_validator"
    assert cmd.update == {"human_feedback": "shorter", "edit_only": True}
    cmd = h({}, HumanChoice(AGENT_REVIEW, None), make_ctx())
    assert cmd.goto == "graph_validator"
    assert cmd.update == {
        "feedback_cycles": 0,
        "reached_max_feedbacks": False,
        "last_validator_feedback": "",
        "edit_only": False,
    }
    assert h({}, HumanChoice(RETRY, None), make_ctx()) is None


# --- Postgres ----------------------------------------------------------------------


@pytest.mark.pg
async def test_resume_from_postgres_in_new_graph():
    db = os.environ["TEST_DATABASE_URL"]
    c = cfg()
    ctx = ctx_for(script())
    async with open_checkpointer(db) as saver:
        out = await build_graph(saver).ainvoke(INPUT, c, context=ctx)
    assert kind(out) == "plan_approval"
    # A fresh saver and graph stand in for a server restart.
    ctx2 = ctx_for(
        {
            "analyser": [WRITE_VERDICT],
            "writer": [ok("ARTICLE")],
            "validator": [ok("_PASS_")],
        }
    )
    async with open_checkpointer(db) as saver2:
        out = await build_graph(saver2).ainvoke(
            Command(resume={"option": "approve"}), c, context=ctx2
        )
    assert kind(out) == "finished"
    assert out["final_article"] == "ARTICLE"
    assert out["user_topic"] == TOPIC
