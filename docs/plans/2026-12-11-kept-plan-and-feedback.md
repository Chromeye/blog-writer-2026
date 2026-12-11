# Plan: keep the plan and the last validator feedback, show them in the Article View

Approved by the owner on 2026-12-11 (post-Plan-3 change, outside the Plan 3 scope).

## Problem

After an article finishes, the Article View shows only the article. The approved plan is stored
(`articles.plan_md`) but not shown there. The validator feedback is lost: `last_validator_feedback`
is set to `""` when the validator passes, when "Finish as is" is chosen and when a human edit pass
starts, so the feedback that shaped the final version is gone.

## Decisions

- **Latest only**: keep the last real validator feedback (not a full history).
- **No checkpoint backfill**: existing articles show their plan at once. Migration 0002 copies
  `last_feedback_md` into the new column where it is set (only when the validator stopped at the
  feedback limit, so it is the last real feedback); other old articles get a feedback panel after
  their next validator round.
- **Applied or not in the panel title** (owner, 2026-12-12): "Last validator feedback (applied)" /
  "(not applied)", from the finished question's `details.reached_max_feedbacks`; no mark while
  there is no finished question (edit pass running or failed). No separate note line.
- The kept feedback lives in **graph state**, so "Keep previous version" (a time-travel revert
  that re-syncs the row from the restored checkpoint) restores the matching feedback with no extra
  code. A row-only column would keep the abandoned pass's feedback after a revert.

## Tasks

### 1. Graph state field `kept_validator_feedback`

- `graph/state.py`: add `kept_validator_feedback: str` to `ResearcherState` and `ValidatorState`.
- `graph/nodes/validator.py`: on real feedback (both the "back to the editor" and the
  "max cycles" paths) also set `kept_validator_feedback` to the text. The pass path, the
  validator-empty question and "Finish as is" leave it alone.
- `graph/nodes/research.py` `change_topic`: reset it to `""`.
- `main.py` `finished_reply` (human edit pass) leaves it alone.
- Tests: validator node (set on feedback and at max cycles; not in the update on pass),
  `change_topic` reset (`CHANGED` dict).

### 2. Article column and sync

- Migration `db/migrations/0002_kept_feedback.sql`:
  `ALTER TABLE articles ADD COLUMN kept_feedback_md text NOT NULL DEFAULT '';` plus the copy from
  `last_feedback_md` above.
- `db/models.py` `Article.kept_feedback_md: str`; `db/repo.py` `_UPDATABLE` gains it.
- `runs/sync.py` `fields_from_update`: map `kept_validator_feedback` → `kept_feedback_md`.
- Tests: sync mapping, change-topic reset clears it, migration version is 2, repo round trip.

### 3. Revert restores it

- Graph-level test in `tests/graph/test_revert_behaviour.py`: after a finished pass whose
  validator gave feedback then passed, an edit pass with new validator feedback that fails,
  revert → `kept_validator_feedback` is the first pass's feedback again.

### 4. API client

- `pnpm gen:api`; `frontend/src/test/factories.ts` default `kept_feedback_md: ""`.

### 5. Article View panels

- Below the article card (left column), two closed `Collapsed` panels:
  - **Approved plan** from `plan_md`.
  - **Last validator feedback** from `kept_feedback_md` (a missing field from an older API counts
    as empty), title marked as above.
- A panel with empty content is not rendered. Not shown for an unfinished article.
- Tests: closed by default, opens to show the text, hidden when empty, applied / not applied / no mark, missing field.

### 6. Checks and docs

- Backend `-m "not live"`, frontend test, typecheck, lint, build.
- CLAUDE.md: note the new state field next to the `change_topic` reset rule.
