# Keep previous version (revert an edit pass): short design

Status: **approved by the owner 2026-12-10**; plan: docs/plans/2026-12-10-plan-2b-keep-previous-version.md. Small change, on branch `plan-2-api-run-manager`, before merge.

## Intent and why

Once an article has finished, the human can send feedback and start an *edit pass*. Today that pass cannot be stopped (Cancel is refused once `completed_at` is set, so a completed article can never end up `cancelled`). If the pass fails, or stops at the validator-empty question, or the human changes their mind, the only way out is Delete. A failed pass also leaves a half-edited draft in `article_md` and in the Markdown export, and when the cause is a model removed from `models.json`, Retry fails every time.

Add **"Keep previous version"**: put the article back to its last finished version, `completed`, ready for new feedback. It works while an edit pass is running, after it failed, and when it is waiting at a mid-pass question.

## Goals, non-goals

- Goals: an edit pass always has an exit that loses nothing; the finished text, plan and sources come back exactly; the next feedback starts a clean pass that sees only the new feedback; works without calling any model.
- Non-goals: undoing a whole finished pass after it completed (that is a new edit); choosing an older version than the last finished one; deleting the abandoned chat lines (the chat stays as an honest record); cancelling a completed article (still refused).

## Approaches considered

- **A. Fork from the saved finished checkpoint (chosen).** Run the graph once with input `None` and a config naming the newest checkpoint where the `finished` question is pending. LangGraph treats this as time travel: it drops the replies stored on that checkpoint, creates a new head, re-runs only the main gate, which asks `finished` again. No model call, no replay. A throwaway spike against Postgres (fake models) showed this works for a failed pass, a pass stopped at the validator-empty question, a cancelled pass, a revert after two finished passes (it lands on the newest), a revert whose target is itself a fork, and two reverts in a row. A new feedback afterwards is the only one in the next prompt.
- **B. Write the finished state onto the latest checkpoint** with `aupdate_state(..., as_node="finished")`. It works mechanically, but it cannot undo the reducer channels, so the abandoned feedback stays in `chat_history` and reaches later prompts, and it needs a hand-kept list of keys to reset. Rejected.
- **C. Store a snapshot in a new column and start a new thread.** Heavy, duplicates state, needs a migration. Rejected.

## Design

- **Endpoint:** `POST /api/articles/{id}/revert` → 202 with the article. `Conflict` (409) unless the article has completed before (`completed_at` set), is in `editing`, `failed` or `needs_input`, and has a finished checkpoint in its history. A `completed` article (nothing to revert) and an article that never finished give 409. Unknown id gives 404.
- **Manager:** `RunManager.revert(article_id)`: reserve the article (`_busy`) like reply/retry/cancel; if a pass is running, cancel it first, using a new reason set (`_reverting`) so the cancel handler writes nothing (as for delete) and the article does not become `cancelled`. Find the newest snapshot in `aget_state_history` whose `interrupts[0].value["kind"] == "finished"`; schedule one run with graph input `None` and the config `{thread_id, checkpoint_ns: "", checkpoint_id}`. `_schedule`, `_run`, `_drive` and `_stream` take an optional config for this. The existing `_settle` then reads the new head (pending `finished`, no failed task) and sets `completed` with the restored article, plan, sources, word count and title, unchanged.
- **Must work without the model:** a revert makes no model call, so it must still work when the article's model is no longer in `models.json` (the case where Retry fails forever). If `context_for` raises for a revert, use a context that is never called, and test it.
- **Never send a `Command(resume=...)` addressed at an old checkpoint** (it replays the old reply and drops the new text). Only input `None` with a `checkpoint_id`. A test guards this.
- **Cancel stays refused for a completed article.** The UI shows "Keep previous version" instead of Cancel during an edit pass.
- **Chat:** a system line "Kept the previous version." is added. The abandoned pass's DB chat rows stay (the graph's own chat history is reverted, so the writer will not see them).

## My calls (for you to check)

1. No schema change: the checkpoint is found by scanning the history (storing its id on the row is a later optimisation if histories get long).
2. `edit_round` is not decremented, and `completed_at` is refreshed by the existing settle (both cosmetic).
3. `_settle` will say the `finished` message again; if it is easy to avoid a duplicate agent line after a revert, the builder may.
4. Keep all checkpoints (never prune with keep_latest: it deletes the target). LangGraph is pinned with == (three packages), with a version guard test and a behaviour test; upgrades follow docs/upgrading-langgraph.md (owner decision 2026-12-10).
5. Status while the revert runs: `queued`, then `completed` within a moment.

## Decisions (owner, 2026-12-10)

- Approach A chosen over B and C.
- LangGraph is pinned exactly, and a failing version guard on any change is intended.
- The revert feature goes in before Plan 2 is merged.

## Tests the builder must write (Postgres, fakes)

(a) pass fails, revert, new feedback: new feedback in the prompt and not the old one, article restored, status completed, no model calls during the revert; (b) pass stops at the validator-empty question, revert, the orphaned question does not resurface, `article_md` restored; (c) revert after two finished passes lands on the second; (d) revert, pass fails, revert again (target is a fork); (e) running pass, revert, new pass works, and the article never becomes `cancelled`; (f) `NO_REPLY` after a revert makes no model call and finds no failed task; (g) revert works when the article's model has been removed; (h) 409 for a completed article, an unfinished article and an article being worked on; (i) API: 202/404/409 and the OpenAPI entry; (j) a guard that no resume command is ever sent with a checkpoint id.

## Docs

Update `docs/api.md` (endpoint, the 409 rules), the plan's "Changes from the technical design" list, and the CLAUDE.md Plan 3 notes: show "Keep previous version" (not Cancel) for an article that has completed and is `editing`, `failed` or `needs_input`; Delete remains available.
