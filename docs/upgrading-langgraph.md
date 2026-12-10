# Upgrading LangGraph

## 1. Why the pin

"Keep previous version" depends on LangGraph internals (time travel from a `checkpoint_id` with input `None`), which changed between recent releases. The three packages `langgraph`, `langgraph-checkpoint` and `langgraph-checkpoint-postgres` are pinned with `==` in `backend/pyproject.toml`, and two tests guard the pin (`backend/tests/test_langgraph_pin.py`): one checks the installed versions, one checks `pyproject.toml`.

## 2. What the revert recipe depends on

1. `graph.astream(None, {thread_id, checkpoint_ns: "", checkpoint_id})` is time travel: it discards the replies stored on that checkpoint and creates a new head.
2. `graph.aget_state_history` returns snapshots newest first, with `snap.interrupts`.
3. Only the main gate re-runs and asks `finished` again, with no model call.
4. A later `Command(resume=NO_REPLY)` or `Command(resume={"text": ...})` on the new head behaves normally.

Behaviour test: `backend/tests/graph/test_revert_behaviour.py`. Manager-level tests: `backend/tests/runs/test_manager.py` (the revert tests).

## 3. The upgrade method

1. Read the release notes of `langgraph`, `langgraph-checkpoint` and `langgraph-checkpoint-postgres` for changes to checkpoints, time travel/replay, `interrupt` or `Command`.
2. On a branch: `cd backend && uv add "langgraph==X" "langgraph-checkpoint==Y" "langgraph-checkpoint-postgres==Z"` (exact versions; this edits `pyproject.toml` and `uv.lock`). Never use `uv lock --upgrade` or a bare `uv add langgraph`.
3. Run `uv run pytest tests/test_langgraph_pin.py`. It FAILS on the version mismatch. That failure is the signal; do not edit `TESTED_VERSIONS` yet.
4. Run `uv run pytest -m "pg and not live" tests/graph/test_revert_behaviour.py tests/runs/test_manager.py`. If these pass, the mechanism still works: go to step 6.
5. If a behaviour test fails, read which assertion broke and map it to the list in section 2. Adapt `finished_checkpoint` in `backend/src/blog_agent/runs/revert.py` and the revert path in `backend/src/blog_agent/runs/manager.py` (`revert`, `_stream`), and re-run. If no working recipe exists on the new version, fall back to approach B in the design doc (write the finished state back with `aupdate_state`; known cost: abandoned feedback stays in the writer's chat context) or stay on the old pin. Do not merge an upgrade with a failing behaviour test.
   Also note: the revert's inert context (`_inert_context` in `backend/src/blog_agent/runs/manager.py`) raises `AssertionError` on attribute access. If a LangGraph release starts probing the run context (`getattr`, `hasattr`, `deepcopy`), the revert tests will fail; adapt the inert context then.
6. Run the full suite (`uv run pytest -q`) and `uv run pytest -m "pg and not live" -q`. Then set `TESTED_VERSIONS` to the new versions, update the "Last verified" line below, and commit pins, lock file and constant together in one commit.

## 4. Last verified

langgraph 1.2.25, langgraph-checkpoint 4.3.2, langgraph-checkpoint-postgres 3.2.1 (2026-12-10)
