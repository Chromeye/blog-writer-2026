from datetime import date

from blog_agent.graph.context import INSTRUCTIONS
from blog_agent.graph.prompts import (
    ArticlePlan,
    DocAnalysis,
    QuerySelection,
    ResearchQueries,
    RoutedReply,
    analyser_prompt,
    chat_notes,
    deep_research_prompt,
    format_tone_samples,
    query_select_prompt,
    router_prompt,
    series_queries_prompt,
    validator_prompt,
    write_check_prompt,
    write_prompt,
    write_with_feedback_prompt,
)
from blog_agent.tone import ToneSample
from tests.fakes import chat_turn


def _shape(msgs):
    assert [m["role"] for m in msgs] == ["system", "user"]
    assert all(isinstance(m["content"], str) for m in msgs)


def test_write_prompt_includes_tone_and_notes():
    msgs = write_prompt(
        "PLAN",
        "DOCS",
        [ToneSample("a b", "TONE")],
        "- rule",
        "Notes from the editor in chat:\n- shorter",
    )
    _shape(msgs)
    assert "PLAN" in msgs[1]["content"]
    assert "TONE" in msgs[1]["content"]
    assert "shorter" in msgs[1]["content"]
    assert "- rule" in msgs[0]["content"]
    assert "DOCS" in msgs[1]["content"]


def test_write_prompt_without_tone_omits_section():
    msgs = write_prompt("PLAN", "DOCS", [], "- rule", "")
    assert "<article>" not in msgs[1]["content"]
    assert "tone of voice" not in msgs[1]["content"]
    assert "tone of voice" not in msgs[0]["content"]
    assert "Notes from the editor" not in msgs[1]["content"]


def test_analyser_prompt_uses_word_target():
    assert "1500 words" in analyser_prompt("t", "d", 1500)[0]["content"]


def test_analyser_prompt_plan_feedback_and_force():
    base = analyser_prompt("t", "d", 2000)
    assert "Revise the plan" not in base[1]["content"]
    assert "Questions are not allowed" not in base[0]["content"] + base[1]["content"]
    msgs = analyser_prompt(
        "t",
        "d",
        2000,
        previous_plan="OLDPLAN",
        plan_feedback="more figures",
        force_plan=True,
        chat_notes="Notes from the editor in chat:\n- x",
    )
    text = msgs[0]["content"] + msgs[1]["content"]
    assert "OLDPLAN" in text
    assert "Revise the plan using this editor feedback" in text
    assert "more figures" in text
    assert "You must produce a plan from the material you have." in text
    assert "Notes from the editor in chat" in text


def test_series_queries_prompt_asks_for_n_queries_and_date():
    msgs = series_queries_prompt("topic X", 3, date(2026, 12, 8))
    _shape(msgs)
    assert "2026-12-08" in msgs[0]["content"]
    assert "topic X" in msgs[1]["content"]
    assert "3 precise search queries" in msgs[1]["content"]
    assert "::" not in msgs[1]["content"]


def test_query_select_prompt():
    msgs = query_select_prompt("T", ["q1", "q2"], 3)
    _shape(msgs)
    assert "<topic>T</topic>" in msgs[1]["content"]
    assert "q1\nq2" in msgs[1]["content"]
    assert "up to 3 queries" in msgs[1]["content"]


def test_deep_research_prompt():
    msgs = deep_research_prompt(["why?", "how?"], date(2026, 12, 8))
    _shape(msgs)
    assert "why?\n\nhow?" in msgs[1]["content"]
    assert "::" not in msgs[1]["content"]


def test_write_check_prompt():
    msgs = write_check_prompt("PLAN", "DOCS")
    _shape(msgs)
    assert "<plan>PLAN</plan>" in msgs[1]["content"]
    assert "<articles>DOCS</articles>" in msgs[1]["content"]


def test_validator_prompt():
    msgs = validator_prompt("PLAN", "ART", "- rule")
    _shape(msgs)
    u = msgs[1]["content"]
    assert "'_PASS_'" in u and "PLAN" in u and "ART" in u and "- rule" in u


def test_write_with_feedback_prompt():
    msgs = write_with_feedback_prompt("FB", "ART", "PLAN", "DOCS", "NOTES")
    _shape(msgs)
    u = msgs[1]["content"]
    for part in ("FB", "ART", "PLAN", "DOCS", "NOTES"):
        assert part in u
    # The editor gets no instructions block, so it is told to keep the citation format.
    assert "[1]" in u and "## Sources" in u


def test_write_with_feedback_prompt_editor_wins():
    msgs = write_with_feedback_prompt("FB", "ART", "PLAN", "DOCS", "NOTES")
    assert "The editor's requests take precedence" in msgs[1]["content"]


def test_write_with_feedback_prompt_latest_editor_request_wins():
    u = write_with_feedback_prompt("FB", "ART", "PLAN", "DOCS", "NOTES")[1]["content"]
    assert (
        "The editor feedback is the editor's latest request: where it contradicts an "
        "older note in chat, follow the editor feedback." in u
    )


def test_validator_prompt_has_no_editor_notes():
    # Owner decision 2026-12-14: the reviewer does not see the editor's messages.
    text = "\n".join(m["content"] for m in validator_prompt("P", "A", "I"))
    assert "editor's requests" not in text
    assert "Notes from the editor" not in text


def test_router_prompt():
    opts = [
        {"id": "change_topic", "label": "Change topic", "needs_text": True},
        {"id": "retry", "label": "Retry"},
        {"id": "cancel", "label": "Cancel"},
    ]
    msgs = router_prompt("Nothing found.", opts, "try again please")
    _shape(msgs)
    assert "feedback" in msgs[0]["content"]
    assert "text" in msgs[0]["content"]
    u = msgs[1]["content"]
    assert "retry: Retry\n" in u and "cancel: Cancel\n" in u
    assert "change_topic: Change topic (needs text)" in u
    assert "Nothing found." in u and "try again please" in u


def test_chat_notes_keeps_typed_turns_for_the_current_topic():
    assert chat_notes([], "AI video") == ""
    h = [
        chat_turn("shorter", id="1"),
        chat_turn("Approve plan", id="2", typed=False),  # a button press
        chat_turn("focus on the old angle", id="3", topic="Old topic"),
        chat_turn("add data", id="4"),
    ]
    assert (
        chat_notes(h, "AI video")
        == "Notes from the editor in chat, oldest first. Where notes contradict each other, "
        "follow the latest:\n- shorter\n- add data"
    )
    assert chat_notes(h[1:3], "AI video") == ""
    assert chat_notes(h, "Old topic") == (
        "Notes from the editor in chat, oldest first. Where notes contradict each other, "
        "follow the latest:\n- focus on the old angle"
    )


def test_format_tone_samples_same_shape():
    out = format_tone_samples([ToneSample("A", "a"), ToneSample("B", "b")])
    assert out == "<article>\n# A\n\na\n</article>\n\n<article>\n# B\n\nb\n</article>"


def test_instructions_ask_for_numbered_citations():
    # Inline [n] markers and one numbered Sources list, not a full link per claim.
    assert "[1], [2]" in INSTRUCTIONS
    assert "## Sources" in INSTRUCTIONS
    assert "1. [Source title](url)" in INSTRUCTIONS
    assert "[text](url)" not in INSTRUCTIONS


def test_schemas():
    assert QuerySelection(has_relevant_queries=False).queries == []
    assert ArticlePlan(has_enough_material=True, plan="p").questions == []
    assert DocAnalysis(verdict="write").questions == []
    assert RoutedReply(option="retry").option == "retry"
    assert RoutedReply(option="retry").text is None
    assert RoutedReply(option="change_topic", text="AI").text == "AI"
    assert ResearchQueries(queries=["a"]).queries == ["a"]
    try:
        ResearchQueries(queries=list("abcdef"))
    except ValueError:
        pass
    else:
        raise AssertionError("max_length not enforced")
