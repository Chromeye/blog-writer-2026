# Keep Previous Version (revert an edit pass) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give an article that has finished an edit pass an exit: "Keep previous version" stops or abandons the current edit pass and puts the article back to its last finished version, ready for new feedback. Pin LangGraph exactly, with a version guard and a behaviour test, so an upgrade can't silently break the mechanism.

**Architecture:** Revert forks the LangGraph thread from the newest checkpoint where the `finished` question was pending: run the graph once with input `None` and a config naming that `checkpoint_id` (LangGraph's time travel). Only the main gate re-runs, asks `finished` again, and no model is called. The existing `RunManager._settle` then restores the row. No schema change. Because this relies on LangGraph 1.2.25 internals, the three LangGraph packages are pinned with `==`, a test fails on any version change, and a graph-level behaviour test says whether the mechanism still works.

**Tech Stack:** Python 3.12, LangGraph 1.2.25 (+ `langgraph-checkpoint` 4.3.2, `langgraph-checkpoint-postgres` 3.2.1), FastAPI, psycopg 3, pytest (Postgres tests marked `pg`).

**Spec:** `docs/plans/2026-12-09-keep-previous-version-design.md` (approved by the owner 2026-12-10). The spike that proved the mechanism used the scratch scripts in the session's scratchpad; its findings are in the spec's "Approaches" and "Design" sections.

## Global Constraints

- The repo is PUBLIC (MIT): no secrets, office hostnames or IPs, in code, docs, tests or commit messages.
- Run tests from `backend/`. Never run bare `pytest -m pg`; use `-m "pg and not live"`. Never set `RUN_LIVE`. Postgres tests use `TEST_DATABASE_URL` (a `*_test` database).
- Resume rule (CLAUDE.md): continue a thread with `Command(resume=reply)` or `Command(resume=NO_REPLY)`, never `None`, **except** the one revert call, which is input `None` **with** a `checkpoint_id`. A `Command(resume=...)` must never be sent with a `checkpoint_id` (it replays the old reply and drops the new text).
- A completed article is never `cancelled`. `cancel()` keeps refusing a row with `completed_at` set.
- Revert makes no model call and must work when the article's model has been removed from `models.json`.
- Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Keep `ruff` clean (`uv run ruff check . && uv run ruff format --check .`).
- New files go under the existing layout: `backend/src/blog_agent/runs/`, `backend/tests/{runs,graph,api}/`, docs in `docs/`.

## Review Focus

Failure modes the design implies that no single task's happy path covers (each gets a test in the task that owns the code):

1. A second request on the same article while a revert runs (two reverts at once, or revert next to reply/retry/delete): exactly one wins, the rest get 409 (Task 3).
2. Revert on an article that never finished or is already at its finished version: 409, not a crash or a no-op that looks like success (Task 3, Task 4).
3. Revert while an edit pass is actually running: the article must end `completed`, never `cancelled`, and never "Failed: Interrupted by a server restart" (Task 3).
4. Revert after the article's model was removed from `models.json` (the case where Retry fails forever) (Task 3).
5. The next feedback after a revert must reach the writer alone: the abandoned feedback must not appear in the prompt, and a bare `NO_REPLY` after a revert must make no model call (Task 2, Task 3).

---

### Task 1: Pin LangGraph, version guard, upgrade method

**Files:**
- Modify: `backend/pyproject.toml:13-14` (the `langgraph` and `langgraph-checkpoint-postgres` lines) and `backend/uv.lock` (via `uv`)
- Create: `backend/tests/test_langgraph_pin.py`
- Create: `docs/upgrading-langgraph.md`
- Modify: `docs/plans/2026-12-09-keep-previous-version-design.md` (status line, "My calls" item 4, new "Decisions" section)

**Interfaces:**
- Consumes: nothing.
- Produces: `TESTED_VERSIONS: dict[str, str]` in `tests/test_langgraph_pin.py` (distribution name to exact version). Task 2's behaviour test docs refer to this file. `docs/upgrading-langgraph.md` is linked from the failure message of the guard test.

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_langgraph_pin.py` (no `pg` mark; they need no database):
  - `TESTED_VERSIONS = {"langgraph": "1.2.25", "langgraph-checkpoint": "4.3.2", "langgraph-checkpoint-postgres": "3.2.1"}` as a module constant with a comment saying: bump only by following `docs/upgrading-langgraph.md`.
  - `test_installed_langgraph_versions_are_the_tested_ones`: for each entry compare `importlib.metadata.version(name)` with the constant. The assertion message must say which package moved and `"Re-run tests/graph/test_revert_behaviour.py and follow docs/upgrading-langgraph.md before changing TESTED_VERSIONS"`.
  - `test_pyproject_pins_exactly_the_tested_versions`: read `backend/pyproject.toml` with `tomllib`; for each name assert `project.dependencies` contains exactly the string `f"{name}=={version}"`.

- [ ] **Step 2: Run them to verify the second fails**

Run: `cd backend && uv run pytest tests/test_langgraph_pin.py -v`
Expected: `test_installed_...` passes (the lock already has these versions); `test_pyproject_pins_exactly_...` FAILS (pyproject has `>=`, and `langgraph-checkpoint` is not a direct dependency).

- [ ] **Step 3: Pin in `pyproject.toml`**: replace the two lines with `"langgraph==1.2.25"`, `"langgraph-checkpoint==4.3.2"`, `"langgraph-checkpoint-postgres==3.2.1"`; add a one-line comment above them: `# Exact pins: the revert feature relies on LangGraph internals. See docs/upgrading-langgraph.md.` Run `uv lock` (must not change any resolved version; check with `git diff --stat backend/uv.lock`, which should show no version changes, only the new direct dependency entry).

- [ ] **Step 4: Run the tests and the whole suite**

Run: `cd backend && uv run pytest tests/test_langgraph_pin.py -v && uv run pytest -q`
Expected: both pin tests PASS; full suite green (469 passed + the 2 new, 3 live deselected).

- [ ] **Step 5: Write `docs/upgrading-langgraph.md`** (plain Markdown, no hostnames). It must contain, in this order:
  1. **Why the pin.** One paragraph: "Keep previous version" depends on LangGraph internals (time travel from a `checkpoint_id` with input `None`), which changed between recent releases; the three packages are pinned with `==`; two tests guard it.
  2. **What the revert recipe depends on** (a numbered list, each item names the test that would catch a change): (1) `graph.astream(None, {thread_id, checkpoint_ns: "", checkpoint_id})` is time travel: it discards the replies stored on that checkpoint and creates a new head; (2) `graph.aget_state_history` returns snapshots newest first with `snap.interrupts`; (3) only the main gate re-runs and asks `finished` again with no model call; (4) a later `Command(resume=NO_REPLY)` or `Command(resume={"text": ...})` on the new head behaves normally. Behaviour test: `backend/tests/graph/test_revert_behaviour.py`. Manager-level tests: `backend/tests/runs/test_manager.py` (revert tests).
  3. **The upgrade method**, as numbered steps:
     1. Read the release notes of `langgraph`, `langgraph-checkpoint` and `langgraph-checkpoint-postgres` for changes to checkpoints, time travel/replay, `interrupt` or `Command`.
     2. On a branch: `cd backend && uv add "langgraph==X" "langgraph-checkpoint==Y" "langgraph-checkpoint-postgres==Z"` (exact versions; this edits `pyproject.toml` and `uv.lock`). Never use `uv lock --upgrade` or a bare `uv add langgraph`.
     3. Run `uv run pytest tests/test_langgraph_pin.py`. It FAILS on the version mismatch. That failure is the signal; do not edit `TESTED_VERSIONS` yet.
     4. Run `uv run pytest -m "pg and not live" tests/graph/test_revert_behaviour.py tests/runs/test_manager.py`. If these pass, the mechanism still works: go to step 6.
     5. If a behaviour test fails, read which assertion broke and map it to the list in section 2. Adapt `finished_checkpoint` in `backend/src/blog_agent/runs/revert.py` and the revert path in `backend/src/blog_agent/runs/manager.py` (`revert`, `_stream`), and re-run. If no working recipe exists on the new version, fall back to approach B in the design doc (write the finished state back with `aupdate_state`; known cost: abandoned feedback stays in the writer's chat context) or stay on the old pin. Do not merge an upgrade with a failing behaviour test.
     6. Run the full suite (`uv run pytest -q`) and `uv run pytest -m "pg and not live" -q`. Then set `TESTED_VERSIONS` to the new versions, update this file's "Last verified" line, and commit pins, lock file and constant together in one commit.
  4. **Last verified:** `langgraph 1.2.25, langgraph-checkpoint 4.3.2, langgraph-checkpoint-postgres 3.2.1 (2026-12-10)`.

- [ ] **Step 6: Update the design doc**: change the status line to `Status: **approved by the owner 2026-12-10**; plan: docs/plans/2026-12-10-plan-2b-keep-previous-version.md`. Replace "My calls" item 4 with: `4. Keep all checkpoints (never prune with keep_latest: it deletes the target). LangGraph is pinned with == (three packages), with a version guard test and a behaviour test; upgrades follow docs/upgrading-langgraph.md (owner decision 2026-12-10).` Add a short `## Decisions (owner, 2026-12-10)` section with three bullets: approach A chosen over B and C; LangGraph pinned exactly, and a failing version guard on any change is intended; the revert feature goes in before Plan 2 is merged.

- [ ] **Step 7: Commit**

```bash
git add backend/pyproject.toml backend/uv.lock backend/tests/test_langgraph_pin.py docs/upgrading-langgraph.md docs/plans/2026-12-09-keep-previous-version-design.md docs/plans/2026-12-10-plan-2b-keep-previous-version.md
git commit -m "build: pin LangGraph exactly, version guard test, upgrade method

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 2: `finished_checkpoint` and the revert behaviour test

**Files:**
- Create: `backend/src/blog_agent/runs/revert.py`
- Create: `backend/tests/graph/test_revert_behaviour.py`

**Interfaces:**
- Consumes: the `graph` fixture (`tests/conftest.py`), `FakeLLM`, `make_ctx`, `script`, `ok`, `good_hit`, `FakeSearch` (`tests/fakes.py`), `NO_REPLY` (`blog_agent.graph.hitl`).
- Produces:
  - `async def finished_checkpoint(graph: CompiledStateGraph, article_id: UUID) -> dict | None` in `blog_agent/runs/revert.py`: the config `{"configurable": {"thread_id": str(article_id), "checkpoint_ns": "", "checkpoint_id": <id>}}` of the newest checkpoint whose first pending interrupt has `kind == "finished"`, or `None` if the thread never reached it. Walk `graph.aget_state_history({"configurable": {"thread_id": str(article_id)}})` (newest first) and return that snapshot's `config`.
  - The behaviour test file, which Task 1's doc names as the upgrade check.

The behaviour test drives the compiled graph directly (no `RunManager`, no row), on Postgres, with fakes. Give it a small helper that starts a thread, answers `plan_approval` with `Command(resume={"option": "approve"})`, and returns at `finished`; and a helper `pending(graph, thread_id)` returning `(snap.interrupts[0].value["kind"], snap)` after `aget_state(cfg, subgraphs=True)`. Delete each thread at the end (`await graph.checkpointer.adelete_thread(...)`). Mark the module `pytestmark = pytest.mark.pg`. Use a fresh `uuid4()` per test.

- [ ] **Step 1: Write the failing tests** (all in `test_revert_behaviour.py`; `FakeLLM` scripts use `writer=[ok("ARTICLE"), RuntimeError("boom"), ...]` so the second writer call raises):
  - `test_finished_checkpoint_is_none_before_the_article_finishes`: stop at plan approval; `finished_checkpoint` returns `None`.
  - `test_revert_after_a_failed_pass_restores_finished_and_makes_no_model_call`: finish; send feedback `"OLD FEEDBACK"`; the pass raises in the writer (`graph.ainvoke` raises or the state shows an error: catch the exception). Count `llm.calls`. Call `finished_checkpoint`, then `graph.ainvoke(None, cfg, context=ctx)`. Assert: `llm.calls` unchanged; the head's pending interrupt kind is `finished`; `final_article == "ARTICLE"`; no task on the head has an error (`has_failed_task(snap)` from `blog_agent.runs.stages` is False); `human_feedback` is `""` or absent.
  - `test_new_feedback_after_revert_uses_only_the_new_feedback`: continue the previous scenario with `Command(resume={"text": "NEW FEEDBACK"})` and a script that returns `ok("ARTICLE NEW")` then validator `_PASS_`; assert the last writer call's messages (`str(messages)`) contain `"NEW FEEDBACK"` and do not contain `"OLD FEEDBACK"`, final article is `"ARTICLE NEW"`, pending kind is `finished`.
  - `test_no_reply_after_a_revert_asks_finished_again_without_a_model_call`: after the revert, `Command(resume=NO_REPLY)`; kind is `finished` again, `llm.calls` unchanged.
  - `test_revert_after_two_finished_passes_lands_on_the_second`: two passes finish (`"ARTICLE"`, `"ARTICLE 2"`), a third raises; the revert restores `"ARTICLE 2"`.
  - `test_revert_twice_in_a_row_is_harmless`: revert, revert again from a fresh `finished_checkpoint`; still `finished`, article unchanged, no model calls.
  - `test_revert_after_a_pass_stopped_at_the_validator_question`: the second validator call returns `empty()` (from `tests.fakes`), so the pass stops at the `validator_empty` question; revert; kind is `finished`, `final_article == "ARTICLE"`.

- [ ] **Step 2: Run to verify they fail**

Run: `cd backend && uv run pytest -m "pg and not live" tests/graph/test_revert_behaviour.py -v`
Expected: FAIL with `ModuleNotFoundError: blog_agent.runs.revert`.

- [ ] **Step 3: Implement `finished_checkpoint`** in `blog_agent/runs/revert.py` with the signature above, a module docstring that says what the function relies on (list in `docs/upgrading-langgraph.md`) and why a `Command(resume=...)` must never use the returned config.

- [ ] **Step 4: Run the behaviour tests**

Run: `cd backend && uv run pytest -m "pg and not live" tests/graph/test_revert_behaviour.py -v`
Expected: all PASS. If a case fails on the pinned versions, stop and report: the spike found it working (see spec), so a failure means the test setup differs, not that the mechanism is wrong.

- [ ] **Step 5: Lint and commit**

```bash
cd backend && uv run ruff check . && uv run ruff format --check .
git add backend/src/blog_agent/runs/revert.py backend/tests/graph/test_revert_behaviour.py
git commit -m "feat: finished_checkpoint and the revert behaviour test

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 3: `RunManager.revert`

**Files:**
- Modify: `backend/src/blog_agent/runs/manager.py` (`__init__`, `_release`, `_forget`, `_schedule`, `_run`, `_drive`, `_stream`, `_on_task_cancelled`; new `revert`)
- Test: `backend/tests/runs/test_manager.py`

**Interfaces:**
- Consumes: `finished_checkpoint` (Task 2); existing `_reserve`, `_release`, `_update`, `_say`, `Conflict`, `_config`.
- Produces: `async def revert(self, article_id: UUID) -> Article` on `RunManager`. Returns the row with `status == "queued"`; the run then ends with the existing `_settle` (status `completed`, `pending_interrupt.kind == "finished"`). Raises `KeyError` (unknown id) and `Conflict` (messages below). Task 4 maps these to 404 and 409.

**Behaviour (implement exactly this):**
- `revert` reserves the article (`_reserve`, released in `finally` like `reply`/`cancel`).
- `Conflict("Nothing to revert: the article has not finished yet")` if `completed_at is None`; `Conflict("The article is already at its last finished version")` if `status == "completed"`; `Conflict("The article is already cancelled")` if `status == "cancelled"`.
- If a run is live: add the id to a new set `self._reverting`, `task.cancel()`, `await asyncio.wait({task})`, then **discard the id from `_reverting` immediately** (so a later shutdown of the new run still ends `failed`, "Interrupted by a server restart"). Re-read the row: if its status is now `completed` (the pass finished before the cancel landed), raise `Conflict("The article is already at its last finished version")`.
- `_on_task_cancelled` writes nothing when `run.id in self._reverting` (the same branch as `_deleting`). `_release` and `_forget` clear `_reverting` wherever they clear `_deleting`.
- Find the checkpoint with `finished_checkpoint` (after any cancel). `None` gives `Conflict("There is no finished version to go back to")`.
- Update the row: `status="queued"`, `pending_interrupt=None`, `error=None`, `failed_stage=None`, `progress_note=""`. Add the system chat line `"Kept the previous version."`. Schedule one run with graph input `None` and the checkpoint config.
- Config plumbing: `_schedule`, `_run`, `_drive` and `_stream` take an optional `config: dict | None = None` (default `_config(run.id)`); `_stream` passes it to `graph.astream`. `_settle` keeps reading the head with `_config(run.id)`.
- A revert never calls `self._context_for` (it makes no model call and must survive a removed model): `_drive` builds an inert `RunContext` for it, in a small helper `_inert_context(params: RunParams) -> RunContext` in `manager.py`, whose `llm`, `search`, `fetcher` and `tone` are placeholder objects that raise `AssertionError("a revert must not use <name>")` on any attribute access. `_drive` knows it is a revert because `config` is not `None`.
- Guard in `_stream`: if `graph_input` is a `Command` and the config has a `checkpoint_id`, raise `RuntimeError("Never resume a command from a checkpoint id")`.

**Test helpers to use** (all in `tests/runs/test_manager.py` already): `completed_article(m, repo)`, `finish`, `new_article`, `make_manager`. Failing pass: `script(writer=[ok("ARTICLE"), RuntimeError("boom")], validator=[ok("_PASS_")])`, then `m.reply(a.id, {"text": "OLD FEEDBACK", "author": "Ana"})` and `finish`; the row is `failed`. A pass that is running: a `FakeLLM` subclass (define it in the test file) whose second `writer` call sets an `asyncio.Event` `entered` and then awaits forever.

- [ ] **Step 1: Write the failing tests** in `tests/runs/test_manager.py`:
  - `test_revert_after_failed_pass_restores_the_finished_article`: failed pass, then `m.revert`; returned row `status == "queued"`; after `finish`: `status == "completed"`, `article_md == "ARTICLE"`, `pending_interrupt["kind"] == "finished"`, `error is None`, `failed_stage is None`; the chat has a `system` line `"Kept the previous version."`; the `FakeLLM` call count did not change during the revert.
  - `test_feedback_after_revert_reaches_the_writer_alone`: continue the previous scenario with `m.reply(a.id, {"text": "NEW FEEDBACK"})` and scripted `ok("ARTICLE NEW")`, `_PASS_`; the last writer call (`str(messages)`) contains `NEW FEEDBACK`, not `OLD FEEDBACK`; row ends `completed` with `article_md == "ARTICLE NEW"`.
  - `test_revert_a_pass_stopped_at_the_validator_question`: validator second call `empty()`; the row is `needs_input` with `completed_at` set and kind `validator_empty`; after revert it is `completed`, `article_md == "ARTICLE"`, kind `finished`.
  - `test_revert_after_two_finished_passes_lands_on_the_second`: writer `["ARTICLE", "ARTICLE 2", RuntimeError("boom")]`; after the failed third, revert gives `"ARTICLE 2"`, `edit_round == 3`.
  - `test_revert_then_fail_then_revert_again`: revert, a new failing pass, revert again; ends `completed` at the same article.
  - `test_revert_while_a_pass_is_running_never_cancels_or_fails_the_article`: running pass blocked in the writer; `await entered`; `m.revert`; `finish`; row `completed`, `status != "cancelled"`; the chat contains no line with `INTERRUPTED`; the old task `.cancelled()` is true; a later `m.reply` with new feedback works.
  - `test_revert_works_after_the_model_was_removed`: pass your own `models` dict to `make_manager`, fail a pass, `models.pop("think-a")`, `m.revert` succeeds and the row ends `completed` (Retry would fail here: assert `m.retry` after a second failed pass raises or ends `failed`, only if cheap; otherwise skip that half).
  - `test_revert_conflicts`: an article at plan approval (never finished) raises `Conflict`; a `completed` article raises `Conflict`; an unknown id raises `KeyError`; `asyncio.gather(m.revert(id), m.revert(id), return_exceptions=True)` on a failed article gives exactly one `Article` and one `Conflict`.
  - `test_no_command_is_ever_sent_with_a_checkpoint_id`: wrap `m._graph.astream` with a spy (monkeypatch) that records `(graph_input, config)`; run the failed-pass-then-revert-then-reply scenario; assert every call whose config has a `checkpoint_id` has `graph_input is None`, and that at least one such call happened. Add a second assertion test that `_stream` raises `RuntimeError` for `Command(resume=...)` with a `checkpoint_id` config.
  - `test_shutdown_after_a_revert_still_marks_the_next_run_interrupted`: a revert, then a new blocked edit pass, then `m.shutdown()`; the row ends `failed` with `INTERRUPTED` (pins the "discard `_reverting` immediately" rule).

- [ ] **Step 2: Run to verify they fail**

Run: `cd backend && uv run pytest -m "pg and not live" tests/runs/test_manager.py -k "revert or checkpoint_id" -v`
Expected: FAIL with `AttributeError: 'RunManager' object has no attribute 'revert'` (and the spy tests failing for the same reason).

- [ ] **Step 3: Implement** the behaviour above in `manager.py`. Keep the existing bookkeeping style (reserve/release, shielded settle untouched).

- [ ] **Step 4: Run the new tests, then the whole manager file**

Run: `cd backend && uv run pytest -m "pg and not live" tests/runs/test_manager.py -v`
Expected: all PASS, including every earlier test.

- [ ] **Step 5: Full suite and lint**

Run: `cd backend && uv run pytest -q && uv run ruff check . && uv run ruff format --check .`
Expected: all green.

- [ ] **Step 6: Commit**

```bash
git add backend/src/blog_agent/runs/manager.py backend/tests/runs/test_manager.py
git commit -m "feat: RunManager.revert puts an article back to its last finished version

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

### Task 4: API endpoint and documentation

**Files:**
- Modify: `backend/src/blog_agent/api/articles.py` (new route next to `retry`)
- Test: `backend/tests/api/test_articles_api.py`
- Modify: `docs/api.md` (endpoint table), `CLAUDE.md` ("Build notes for Plan 3", "Status", "Next steps"), `docs/plans/2026-12-09-plan-2-api-run-manager.md` ("Changes from the technical design" list)

**Interfaces:**
- Consumes: `RunManager.revert` (Task 3), the `retry` route as the pattern, `_article`, `_not_found`.
- Produces: `POST /api/articles/{article_id}/revert` → `202` with the `Article`; `404` string detail (unknown id); `409` string detail (the `Conflict` message).

- [ ] **Step 1: Write the failing tests** in `tests/api/test_articles_api.py`, following the `make_client` style of the existing retry tests:
  - `test_revert_returns_202_and_restores_the_finished_article`: create an article through the API and drive it to finished and through a failing edit pass (script as in Task 3, using the API's `reply` endpoint and `deps.manager.wait`); `POST .../revert` gives 202 with `status == "queued"`; after `deps.manager.wait`, `GET /api/articles/{id}` shows `status == "completed"` and the finished article text.
  - `test_revert_conflicts_and_not_found`: unknown id gives 404 with a string `detail`; an article that never finished gives 409 with a string `detail`; a `completed` article gives 409.
  - `test_revert_is_in_the_openapi_schema`: `/openapi.json` has `/api/articles/{article_id}/revert` with a `post`.

- [ ] **Step 2: Run to verify they fail**

Run: `cd backend && uv run pytest -m "pg and not live" tests/api/test_articles_api.py -k revert -v`
Expected: FAIL (404 or 405 on the missing route).

- [ ] **Step 3: Implement the route** `revert(article_id: UUID, deps: Deps) -> Article` with `@router.post("/articles/{article_id}/revert", status_code=202)`, the same `try/except KeyError/Conflict` mapping as `retry`. Update the module docstring list.

- [ ] **Step 4: Run the API tests and the full suite**

Run: `cd backend && uv run pytest tests/api -m "pg and not live" -v && uv run pytest -q && uv run ruff check . && uv run ruff format --check .`
Expected: all green.

- [ ] **Step 5: Docs.**
  - `docs/api.md`: add the row `| POST /articles/{id}/revert | 202 the article, queued; it ends completed at its last finished version | 404; 409 never finished, already at its finished version, already cancelled, or another request is working on it |` after the `retry` row, and one sentence under the table: revert needs no model (it works even if the article's model was removed) and keeps the abandoned chat lines.
  - `CLAUDE.md`: in "Build notes for Plan 3" add one bullet: show **Keep previous version** (not Cancel) for an article with `completed_at` set that is `editing`, `failed` or `needs_input`; Delete stays; after it the article is `completed` with the `finished` question again. In "Status" add one line that Plan 2 includes the revert (2026-12-10) and that LangGraph is pinned `==` (see `docs/upgrading-langgraph.md`). In "Next steps", mention that upgrading LangGraph follows that doc.
  - `docs/plans/2026-12-09-plan-2-api-run-manager.md`: add item `8.` to "Changes from the technical design": revert endpoint added (owner decision 2026-12-10), design in `docs/plans/2026-12-09-keep-previous-version-design.md`.
  - Open `docs/api.md` and check the usage of "completed" and the 409 wording is consistent with the table.

- [ ] **Step 6: Commit**

```bash
git add backend/src/blog_agent/api/articles.py backend/tests/api/test_articles_api.py docs/api.md CLAUDE.md docs/plans/2026-12-09-plan-2-api-run-manager.md
git commit -m "feat(api): POST /articles/{id}/revert, docs

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
```

---

## Self-review (done when the plan was written)

- **Spec coverage:** endpoint and 409 rules (Task 4, Task 3); manager flow incl. `_reverting`, inert context, config plumbing (Task 3); no replay guard (Task 3 test and `_stream` guard; Task 2 behaviour); tests (a) to (j) of the design map to Task 3 and Task 2 (b: validator question, c: two passes, d: revert-fail-revert, e: running pass, f: `NO_REPLY` in Task 2, g: removed model, h: conflicts, i: API tests, j: spy); docs list (Task 4); the pin, both guard tests and the upgrade method, and the decision record (Task 1).
- **Type consistency:** `finished_checkpoint(graph, article_id) -> dict | None` (Task 2) is the one used in Task 3; `revert(article_id) -> Article` (Task 3) is the one Task 4 calls; `TESTED_VERSIONS` (Task 1) is named in the doc.
- **Known judgement left to the builder:** the exact fake classes in the tests (the blocking `FakeLLM` subclass), the placeholder-object helper for the inert context, and the wording of docstrings.
