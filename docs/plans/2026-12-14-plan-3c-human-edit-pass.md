# Human Edit Pass Implementation Plan (sub-plan to Plan 3)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Feedback typed on a finished article is applied in one rewrite and the article is completed again; the agent review loop runs only when the human presses **Review with the agent**; and in the writer's rewrite prompt the human's requests win over agent feedback. The validator does not see the human's messages.

**Architecture:** A new state flag `edit_only` makes `write_with_feedback` end the validator subgraph after one rewrite. The `finished` question gains one option, `agent_review`, which starts today's validator loop. Typed text on the `finished` question stays feedback without the reply router. The `write_with_feedback` prompt states that the editor's requests take precedence; the validator prompt is unchanged.

**Tech Stack:** Python 3.12, LangGraph (pinned), pytest; Next.js + Vitest (frontend).

**Spec:** `docs/plans/2026-12-14-human-edit-pass-design.md`

## Global Constraints

- New option id: `agent_review`, label `Review with the agent`.
- New state field: `edit_only: bool`, on `ResearcherState` and `ValidatorState`, reset to `False` in `change_topic` (`graph/nodes/research.py`) per the CLAUDE.md reset-list rule.
- Typed text on the `finished` question is always `FEEDBACK`; the router model is not called.
- Cancel on `finished` stays refused (it is not among the offered options).
- Resuming rules unchanged: `Command(resume=hitl.NO_REPLY)`, never `None`.
- Backend checks: `pytest -m "not live"` from `backend/`. Frontend: `pnpm test`, `pnpm typecheck`, `pnpm lint`, `pnpm build`.

## Review Focus

1. Human pass after the agent stopped at the limit: the Article View still marks the kept agent feedback "(not applied)" (details unchanged by the one-rewrite pass). Test in Task 2.
2. Keep previous version after a one-rewrite pass returns the pre-pass article. Test in Task 2.
3. The `validator_empty` **Override** path still runs the validator after its rewrite (`edit_only` is false there). Test in Task 2.
4. Plain text on the finished question never calls the router, even text like "review it with the agent". Test in Task 1.
5. A `retry` after a failed one-rewrite pass (`empty_output` with `retry_node=write_with_feedback`) still ends after the rewrite (the flag survives the failure). Test in Task 2.

---

### Task 1: Option, reply resolution and prompts

**Files:**
- Modify: `backend/src/blog_agent/graph/hitl.py`, `backend/src/blog_agent/graph/prompts.py`
- Test: `backend/tests/graph/test_hitl.py`, `backend/tests/graph/test_prompts.py`

**Interfaces:**
- Produces: `hitl.AGENT_REVIEW = "agent_review"`; `hitl.FINISHED_OPTIONS: list[Option] = [{"id": "agent_review", "label": "Review with the agent"}]`.

- [ ] **Step 1: Write the failing tests**
  - `test_finished_text_is_feedback_without_router`: a `finished` question with `FINISHED_OPTIONS`, reply `{"text": "review it with the agent"}` → `HumanChoice("feedback", "review it with the agent")`; the fake LLM has no `router` calls.
  - `test_finished_agent_review_button`: reply `{"option": "agent_review"}` → `HumanChoice("agent_review", None)`.
  - `test_write_with_feedback_prompt_editor_wins`: the user message contains `The editor's requests take precedence`.
  - `test_validator_prompt_has_no_editor_notes`: `validator_prompt("P", "A", "I")` has no `editor` text (guards the owner's decision).
- [ ] **Step 2: Run** `pytest tests/graph/test_hitl.py tests/graph/test_prompts.py -v`. Expected: the first 3 new tests FAIL; the validator guard passes.
- [ ] **Step 3: Implement.** In `resolve_reply`, after the button check: `if q["kind"] == "finished": return HumanChoice(FEEDBACK, text) if text else None`. Prompt, exact copy, in `write_with_feedback_prompt` (after the feedback block): `The editor's requests take precedence. If reviewer feedback contradicts the editor's feedback or the editor's notes in chat, follow the editor and ignore that part of the reviewer feedback.`
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat: finished-question review option; editor requests win in the rewrite prompt`.

### Task 2: Graph: one-rewrite pass and agent review

**Files:**
- Modify: `backend/src/blog_agent/graph/state.py`, `graph/nodes/main.py`, `graph/nodes/validator.py`, `graph/nodes/research.py`, `runs/stages.py`
- Test: `backend/tests/graph/test_build.py`, `tests/graph/nodes/test_validator.py`, `tests/graph/nodes/test_research.py`, `tests/graph/test_revert_behaviour.py`, `tests/runs/test_stages.py`

**Interfaces:**
- Consumes: `AGENT_REVIEW`, `FINISHED_OPTIONS` from Task 1.
- Produces: state `edit_only: bool`; progress event `{"kind": "applying_feedback"}` → text `Applying your feedback.` (stage 4).

- [ ] **Step 1: Write the failing tests**
  - Replace `test_human_feedback_pass_resets_cycles` with `test_human_feedback_pass_rewrites_once`. Same first pass (`max_feedback_cycles=1`, ends at fb2 with `reached_max_feedbacks=True`). Then `text="make it shorter"` → `finished`; one more `writer` call whose prompt has "make it shorter" and the first article; **no** new `validator` call; `final_article` is the new text; `edit_only` is False; interrupt `details` still `{"reached_max_feedbacks": True, "last_validator_feedback": "fb2"}`; `kept_validator_feedback == "fb2"`; options `== FINISHED_OPTIONS`.
  - `test_agent_review_runs_full_loop`: from a finished article, `option="agent_review"` → validator runs with `feedback_cycles` reset to 0 (script: fb → rewrite → `_PASS_`); ends `finished` with details `{"reached_max_feedbacks": False, "last_validator_feedback": ""}`; the `agent_review` reply is in `chat_history` only as a button press (not in `chat_notes`).
  - `test_agent_review_writer_sees_editor_notes`: after `text="no jargon"` then `option="agent_review"` with validator feedback, the rewrite prompt contains `- no jargon` and the precedence sentence; the validator prompt does not contain `no jargon`.
  - `test_happy_path_pauses_for_plan_then_finishes`: change `value["options"] == []` to `== FINISHED_OPTIONS`.
  - `test_override_still_validates` (validator node or build test): `validator_empty` → `override` with text → `write_with_feedback` → `validator` runs.
  - `test_edit_only_retry_ends_after_rewrite`: writer returns empty on the one-rewrite pass → `empty_output` question; `option="retry"` → rewrite succeeds → `finished` with no validator call.
  - `test_revert_after_one_rewrite_pass` (in `test_revert_behaviour.py`): finished → text pass → revert to the finished checkpoint → pre-pass article.
  - `change_topic` reset test: `CHANGED` includes `"edit_only": False`.
  - `test_stages.py`: `"applying_feedback"` → `"Applying your feedback."`, stage 4.
- [ ] **Step 2: Run** `pytest tests/graph tests/runs/test_stages.py -m "not live" -v`. Expected: the new and changed tests FAIL.
- [ ] **Step 3: Implement.**
  - `finished()` passes `FINISHED_OPTIONS`.
  - `finished_reply`: `FEEDBACK` → `Command(goto=GRAPH_VALIDATOR, update={"human_feedback": text, "edit_only": True})`; leave `feedback_cycles`, `reached_max_feedbacks`, `last_validator_feedback` untouched. `AGENT_REVIEW` → `Command(goto=GRAPH_VALIDATOR, update={"feedback_cycles": 0, "reached_max_feedbacks": False, "last_validator_feedback": "", "edit_only": False})` (today's reset; `validator_start` then goes to `validator`).
  - `write_with_feedback`: when `state.get("edit_only")`, call `report("applying_feedback")` first; on success go to `END` with `edit_only: False` (plus the existing clears); otherwise go to `VALIDATOR` as today. The failure path keeps the flag.
  - `state.py`: add `edit_only: bool` to both state types; `research.py` `change_topic` resets it; `stages.py`: `EVENT_STAGE["applying_feedback"] = 4` and the text case.
- [ ] **Step 4: Run** `pytest -m "not live"` from `backend/`. Expected: all PASS (fix any other test that asserted `options == []` on `finished`).
- [ ] **Step 5: Commit** `feat: human feedback on a finished article rewrites once; agent review on request`.

### Task 3: API reply check and CLI

**Files:**
- Modify (only if a test fails): `backend/src/blog_agent/runs/manager.py`, `backend/src/blog_agent/cli.py`
- Test: `backend/tests/runs/test_manager.py`, `backend/tests/api/test_articles_api.py`, `backend/tests/test_cli.py`

**Interfaces:**
- Consumes: `FINISHED_OPTIONS` from Task 1; the graph behaviour from Task 2.

- [ ] **Step 1: Write the failing tests**
  - API: on a `completed` article `POST /reply {"option": "agent_review"}` → 200, status `editing`, user chat message text `Review with the agent`; `{"option": "cancel"}` still 422.
  - CLI: at the finished question the option list printed by `drive` includes `Review with the agent`.
- [ ] **Step 2: Run** `pytest tests/runs/test_manager.py tests/api/test_articles_api.py tests/test_cli.py -m "not live" -v`. Expected: FAIL only where the code assumes `finished` has no options; otherwise PASS (then no code change needed).
- [ ] **Step 3: Fix** what failed (`_check_reply` already validates against the offered options).
- [ ] **Step 4: Run** `pytest -m "not live"`. Expected: all PASS.
- [ ] **Step 5: Commit** `test: agent review reply through the API and CLI`.

### Task 4: Frontend button and docs

**Files:**
- Modify: `frontend/src/lib/options.ts`, `frontend/src/api/schema.d.ts` (via `pnpm gen:api`), `docs/api.md`, `CLAUDE.md`
- Test: `frontend/src/lib/options.test.ts` (or the existing options test), `frontend/src/components/chat/ChatPanel.test.tsx`

**Interfaces:**
- Consumes: option `agent_review` on the `finished` question.

- [ ] **Step 1: Write the failing tests**
  - `visibleOptions` on a `finished` question with `agent_review` returns that option.
  - `ChatPanel`: a completed article shows a `Review with the agent` button; clicking it sends `{option: "agent_review"}`; the button is disabled while the article is `editing` (existing lock).
- [ ] **Step 2: Run** `pnpm test`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Remove the `finished` early return in `visibleOptions` (Cancel stays filtered). Run `pnpm gen:api` if the schema changed. Docs: `docs/api.md` option list gains `agent_review`; CLAUDE.md "Phase 1 decisions" stage 6 row and the Plan 3 build notes ("a `completed` article has the `finished` question with no options") describe the new behaviour; add `edit_only` next to the `change_topic` reset rule; add this plan to Status / Next steps.
- [ ] **Step 4: Run** `pnpm test && pnpm typecheck && pnpm lint && pnpm build` in `frontend/`, and `pytest -m "not live"` in `backend/`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(ui): Review with the agent button on finished articles; docs`.
