import pytest
from langgraph.checkpoint.memory import InMemorySaver

from blog_agent.cli import _render, _save_article, drive, parse_answer
from blog_agent.graph.build import build_graph
from blog_agent.graph.hitl import (
    NO_RELEVANT_OPTIONS,
    PLAN_OPTIONS,
    REASK_PREFIX,
    question,
)
from blog_agent.graph.prompts import RoutedReply
from blog_agent.llm.types import EmptyLLMOutput
from tests.fakes import (
    WRITE_VERDICT,
    FakeLLM,
    FlakySearch,
    gen,
    good_hit,
    make_ctx,
    make_hit,
    ok,
    plan,
    script,
    sel,
)
from tests.graph.test_build import INPUT, calls, ctx_for, prompt_text

RESUME = "uv run blog-agent resume --thread {}"


def test_cli_answer_parsing():
    opts = NO_RELEVANT_OPTIONS
    assert parse_answer("2", opts) == {"option": opts[1]["id"]}
    assert parse_answer("make it shorter", opts) == {"text": "make it shorter"}


def test_answer_parsing_edges():
    opts = NO_RELEVANT_OPTIONS
    assert parse_answer(" 1 ", opts) == {"option": "change_topic"}
    assert parse_answer("4", opts) == {"option": "cancel"}
    # Out of range, or no options at all: the number is just text.
    assert parse_answer("5", opts) == {"text": "5"}
    assert parse_answer("0", opts) == {"text": "0"}
    assert parse_answer("1", []) == {"text": "1"}
    assert parse_answer("1", PLAN_OPTIONS) == {"option": "approve"}


def answers(*lines: str):
    """An `ask` that returns the scripted lines, then behaves like a closed stdin."""
    queue = list(lines)
    prompts: list[str] = []

    def ask(prompt: str = "") -> str:
        prompts.append(prompt)
        if not queue:
            raise EOFError
        return queue.pop(0)

    ask.prompts = prompts  # type: ignore[attr-defined]
    return ask


class Out(list):
    def __call__(self, text: str = "") -> None:
        self.append(text)

    def stages(self) -> list[str]:
        return [line for line in self if line.startswith("[stage ")]


async def run(g, ctx, thread, first_input, *lines, articles_dir):
    out = Out()
    ask = answers(*lines)
    code = await drive(
        g, ctx, thread, first_input, ask=ask, out=out, articles_dir=articles_dir
    )
    return code, out, ask


async def test_happy_path_with_one_feedback_pass(tmp_path):
    llm_script = script(
        writer=[ok("ARTICLE"), ok("ARTICLE 2")],
        validator=[ok("_PASS_"), ok("_PASS_")],
    )
    ctx = ctx_for(llm_script)
    g = build_graph(InMemorySaver())
    code, out, _ = await run(
        g, ctx, "t1", INPUT, "1", "make it shorter", "", articles_dir=tmp_path
    )
    assert code == 0
    assert out[0] == f"Thread t1. Resume with: {RESUME.format('t1')}"
    assert out.stages() == [
        "[stage 1/6] Researching topic",
        "[stage 2/6] Approve plan",
        "[stage 3/6] Writing the article",
        "[stage 4/6] Feeding back (agent)",
        "[stage 6/6] Finished article",
        "[stage 4/6] Feeding back (agent)",
        "[stage 6/6] Finished article",
    ]
    assert "  Found 1 source (1 from search-result text)." in out
    # The reviewer's progress line comes after the stage it belongs to.
    first_pass = out.index("[stage 4/6] Feeding back (agent)")
    assert out[first_pass + 1] == "  Reviewer pass 1 of up to 3."
    assert "PLAN" in out  # the plan Markdown
    assert "  1. Approve plan" in out
    assert "ARTICLE" in out and "ARTICLE 2" in out  # each finished article is shown
    path = tmp_path / "t1.md"
    assert path.read_text() == "ARTICLE 2"
    assert out[-1] == f"Article saved to {path}"
    assert "make it shorter" in "\n".join(
        m["content"] for m in calls(ctx, "writer")[1][2]
    )


async def test_cancel_prints_cancelled_and_exits_0(tmp_path):
    ctx = ctx_for(script(), [[make_hit("https://a.example/1", 0.1)]])
    g = build_graph(InMemorySaver())
    code, out, _ = await run(g, ctx, "t2", INPUT, "4", articles_dir=tmp_path)
    assert code == 0
    assert "  4. Cancel" in out
    assert "  0.10  Title for https://a.example/1  https://a.example/1" in out
    assert out[-1] == "Cancelled."
    assert not (tmp_path / "t2.md").exists()


async def test_invariant_failure_exits_1_then_resume_continues(tmp_path):
    ctx = make_ctx(llm=FakeLLM(script()), search=FlakySearch([[good_hit()]]))
    g = build_graph(InMemorySaver())
    code, out, _ = await run(g, ctx, "t3", INPUT, articles_dir=tmp_path)
    assert code == 1
    assert out[-2:] == [
        "Failed at stage 1: boom",
        f"Resume with: {RESUME.format('t3')}",
    ]

    code, out, _ = await run(g, ctx, "t3", None, "1", "", articles_dir=tmp_path)
    assert code == 0
    assert out.stages()[0] == "[stage 1/6] Researching topic"
    assert (tmp_path / "t3.md").read_text() == "ARTICLE"
    # Resumed from the checkpoint: query generation and selection were not repeated.
    assert len(calls(ctx, "query_gen")) == 3
    assert len(calls(ctx, "query_select")) == 1


async def test_needs_text_option_asks_for_text_and_stop_then_resume(tmp_path):
    llm_script = script(
        query_gen=[gen("old")] * 3 + [gen("new")] * 3,
        query_select=[sel("s-old"), sel("s-new")],
    )
    hits = [[make_hit("https://a.example/1", 0.1)], [good_hit("https://b.example/2")]]
    ctx = ctx_for(llm_script, hits)
    g = build_graph(InMemorySaver())
    # "1" is Change topic, which needs the new topic; then stdin closes at the plan.
    code, out, ask = await run(g, ctx, "t4", INPUT, "1", "new", articles_dir=tmp_path)
    assert code == 130
    assert ask.prompts[1] == "Change topic and retry: "
    assert out[-1] == f"Stopped. Resume with: {RESUME.format('t4')}"
    assert all(
        "Topic: new" in "\n".join(m["content"] for m in c[2])
        for c in calls(ctx, "query_gen")[3:]
    )

    # Resuming at a question shows it again without running anything first.
    code, out, _ = await run(g, ctx, "t4", None, "1", "", articles_dir=tmp_path)
    assert code == 0
    assert out.stages()[:2] == [
        "[stage 2/6] Approve plan",
        "[stage 3/6] Writing the article",
    ]
    assert (tmp_path / "t4.md").read_text() == "ARTICLE"


async def test_failure_inside_a_gate_resumes_without_asking_again(tmp_path):
    """The router fails after the reply: resume replays that reply, not a new one."""
    llm_script = script(
        router=[
            ConnectionError("router down"),
            ok(parsed=RoutedReply(option="feedback")),
        ],
        analyser=[plan("PLAN-ONE"), plan("PLAN-TWO"), WRITE_VERDICT],
    )
    ctx = ctx_for(llm_script)
    g = build_graph(InMemorySaver())
    code, out, _ = await run(
        g, ctx, "t7", INPUT, "shorter please", articles_dir=tmp_path
    )
    assert code == 1
    assert out[-2:] == [
        "Failed at stage 2: router down",
        f"Resume with: {RESUME.format('t7')}",
    ]

    code, out, ask = await run(g, ctx, "t7", None, "1", "", articles_dir=tmp_path)
    assert code == 0
    # The first thing asked is the regenerated plan, not the one already answered.
    assert "PLAN-ONE" not in out
    assert out.index("PLAN-TWO") < out.index("  1. Approve plan")
    assert out.count("  1. Approve plan") == 1
    assert len(ask.prompts) == 2  # approve, then the empty line at the finished article
    # The stored reply went to the router once more, and was not reused after that.
    assert [prompt_text(c).count("shorter please") for c in calls(ctx, "router")] == [
        1,
        1,
    ]
    assert len(calls(ctx, "analyser")) == 3
    assert (tmp_path / "t7.md").read_text() == "ARTICLE"


async def test_resume_after_a_failure_does_not_reuse_the_last_answer(tmp_path):
    """Approve, then write_check fails; resumed, its next question is asked afresh."""
    llm_script = script(
        analyser=[
            plan(),
            ConnectionError("net down"),
            EmptyLLMOutput("analyser"),
            WRITE_VERDICT,
        ]
    )
    ctx = ctx_for(llm_script)
    g = build_graph(InMemorySaver())
    code, out, _ = await run(g, ctx, "t9", INPUT, "1", articles_dir=tmp_path)
    assert (code, out[-2]) == (1, "Failed at stage 3: net down")

    code, out, ask = await run(g, ctx, "t9", None, "1", "", articles_dir=tmp_path)
    assert code == 0
    assert "  2. Retry without thinking" in out
    assert not any(line.startswith(REASK_PREFIX) for line in out)
    assert len(ask.prompts) == 2
    assert (tmp_path / "t9.md").read_text() == "ARTICLE"


async def test_resume_after_cancel_does_not_ask_again(tmp_path):
    ctx = ctx_for(script(), [[make_hit("https://a.example/1", 0.1)]])
    g = build_graph(InMemorySaver())
    code, out, _ = await run(g, ctx, "t8", INPUT, "4", articles_dir=tmp_path)
    assert (code, out[-1]) == (0, "Cancelled.")

    code, out, ask = await run(g, ctx, "t8", None, articles_dir=tmp_path)
    assert (code, out[-1]) == (0, "Cancelled.")
    assert ask.prompts == []


async def test_empty_answer_is_asked_again(tmp_path):
    g, ctx = build_graph(InMemorySaver()), ctx_for(script())
    code, _, ask = await run(
        g, ctx, "t5", INPUT, "", "  ", "1", "", articles_dir=tmp_path
    )
    assert code == 0
    assert len(ask.prompts) == 4


async def test_resume_unknown_thread_exits_1(tmp_path):
    g = build_graph(InMemorySaver())
    code, out, _ = await run(g, make_ctx(), "nope", None, articles_dir=tmp_path)
    assert code == 1
    assert out[-1] == "No run found for thread nope."


async def test_run_on_existing_thread_is_refused(tmp_path):
    g, ctx = build_graph(InMemorySaver()), ctx_for(script())
    await run(g, ctx, "t6", INPUT, articles_dir=tmp_path)
    code, out, _ = await run(g, ctx, "t6", INPUT, articles_dir=tmp_path)
    assert code == 1
    assert out[-1] == f"Thread t6 already has a run. {RESUME.format('t6')}"


@pytest.mark.parametrize("argv", [["run", "--topic", "x"], ["resume"], []])
def test_main_rejects_bad_arguments(argv):
    from blog_agent.cli import main

    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2


@pytest.fixture
def cli_mod(monkeypatch):
    """blog_agent.cli with the real `.env` kept out of the test."""
    from blog_agent import cli

    monkeypatch.setattr(cli, "load_env_file", lambda: None)
    return cli


def test_main_config_error_names_fields_not_values(cli_mod, monkeypatch, capsys):
    from blog_agent.config import EnvSettings

    for name in (
        "DATABASE_URL",
        "MODELS_FILE",
        "TAVILY_API_KEY",
        "CRAWL_FARM_URL",
        "CRAWL_FARM_KEY",
        "TONE_SAMPLES_DIR",
    ):
        monkeypatch.delenv(name, raising=False)

    def settings():
        return EnvSettings(
            _env_file=None, database_url="postgresql://u:hunter2@db.example/b"
        )

    monkeypatch.setattr(cli_mod, "load_settings", settings)
    assert cli_mod.main(["resume", "--thread", "x"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("Configuration error: ")
    assert "tavily_api_key: Field required" in err
    assert "hunter2" not in err


def test_main_hands_thread_and_input_to_the_driver(cli_mod, monkeypatch):
    seen = []

    async def fake_run(settings, ctx, thread_id, first_input):
        seen.append((thread_id, first_input))
        return 7

    monkeypatch.setattr(cli_mod, "load_settings", lambda: "settings")
    monkeypatch.setattr(cli_mod, "_context", lambda settings, args: "ctx")
    monkeypatch.setattr(cli_mod, "_run", fake_run)

    argv = ["run", "--topic", "AI video", "--company", "streameye"]
    assert cli_mod.main(argv) == 7
    assert cli_mod.main([*argv, "--thread", "mine"]) == 7
    assert cli_mod.main(["resume", "--thread", "mine"]) == 7
    topic = {"user_topic": "AI video", "company": "streameye"}
    assert len(seen[0][0]) == 32 and seen[0][1] == topic  # a new uuid4 hex
    assert seen[1:] == [("mine", topic), ("mine", None)]


def test_context_uses_flags_then_defaults(cli_mod, monkeypatch):
    from tests.fakes import ep

    models = {"loc": ep("loc", local=True), "cloud": ep("cloud")}
    built = []
    monkeypatch.setattr(cli_mod, "load_models", lambda path: models)
    monkeypatch.setattr(
        cli_mod, "build_context", lambda s, params, choice: built.append(choice)
    )
    args = cli_mod._parser().parse_args(
        ["resume", "--thread", "t", "--thinking-model", "cloud"]
    )
    cli_mod._context(type("S", (), {"models_file": "m.json"})(), args)
    assert (built[0].thinking_model, built[0].fast_model) == ("cloud", "loc")


def test_render_best_results_without_a_score():
    q = question(
        "no_relevant_results",
        1,
        "Nothing relevant.",
        NO_RELEVANT_OPTIONS,
        details={
            "cutoff": 0.5,
            "best": [
                {"title": "T1", "url": "https://a.example/1", "score": 0.42},
                {"title": "T2", "url": "https://a.example/2"},
            ],
        },
    )
    out = Out()
    _render(q, {}, out)
    assert "  0.42  T1  https://a.example/1" in out
    assert "  ----  T2  https://a.example/2" in out


def test_saved_article_is_utf8(tmp_path):
    path = _save_article(tmp_path, "t", "Café — naïve “quotes” 🎬")
    assert path.read_bytes().decode("utf-8") == "Café — naïve “quotes” 🎬"


def test_main_unreachable_database_exits_1_without_the_url(
    cli_mod, monkeypatch, capsys
):
    from contextlib import asynccontextmanager

    import psycopg

    @asynccontextmanager
    async def unreachable(url):
        raise psycopg.OperationalError(f"connection to {url} failed")
        yield

    settings = type("S", (), {"database_url": "postgresql://u:hunter2@db.example/b"})
    monkeypatch.setattr(cli_mod, "load_settings", lambda: settings)
    monkeypatch.setattr(cli_mod, "_context", lambda settings, args: "ctx")
    monkeypatch.setattr(cli_mod, "open_checkpointer", unreachable)
    assert cli_mod.main(["resume", "--thread", "t"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "Cannot reach the database: OperationalError\n"
    assert "db.example" not in captured.out + captured.err


async def test_finished_offers_agent_review(tmp_path):
    llm_script = script(
        writer=[ok("ARTICLE"), ok("ARTICLE 2")],
        validator=[ok("_PASS_"), ok("- fix it"), ok("_PASS_")],
    )
    ctx = ctx_for(llm_script)
    g = build_graph(InMemorySaver())
    code, out, _ = await run(g, ctx, "t1", INPUT, "1", "1", "", articles_dir=tmp_path)
    assert code == 0
    assert "  1. Review with the agent" in out
    assert len(calls(ctx, "validator")) == 3
    assert (tmp_path / "t1.md").read_text() == "ARTICLE 2"
