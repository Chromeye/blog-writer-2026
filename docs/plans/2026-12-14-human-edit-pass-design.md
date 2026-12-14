# Design: human feedback on a finished article applies once, agent review on request

Approved by the owner on 2026-12-14 (post-Plan-3 change, a sub-plan to Plan 3, before Plan 4).

## Problem

Feedback typed on a finished article (stage 6, or "Edit article" from the Article View) is applied
in one rewrite (`validator_start` → `write_with_feedback`), and then `finished_reply` resets
`feedback_cycles` and the validator loop runs again with the full `max_feedback_cycles`. So:

- the human never sees the version with only their change;
- the validator sees only plan + instructions, not the human's requests, so its rewrites can undo them;
- every human pass costs a full agent loop the human may not want. The human already knows which
  validator feedback was left unapplied and can include it in their own request.

## Decisions (owner)

- Human feedback on a finished article is applied in **one rewrite**, then the article is
  **completed** again (back at the `finished` question). No validator run.
- The `finished` question offers one option, **Review with the agent**: runs the validator loop
  (validator ↔ `write_with_feedback`, full `max_feedback_cycles`), then completed again. Typed text
  stays feedback for a one-rewrite pass, as many times as wanted.
- **Human requests win, in the writer only**: the `write_with_feedback` prompt gets a clear
  instruction that where reviewer (agent) feedback contradicts the editor's requests (the editor
  feedback and the editor's chat messages), the editor's requests win.
- **The validator does not see the human's messages** (owner, 2026-12-14: it already has too much
  on its plate). It stays an independent check against plan + instructions; the writer enforces
  the human's requests. Accepted cost: in an agent review the validator may keep raising a point
  the human chose on purpose, and the kept feedback may list it as "(not applied)".
- Keep previous version and the Article View "Edit article" behave the same as before (each pass is
  still a checkpointed pass that can be reverted).

## Approaches considered

1. **Picked:** human pass = one rewrite then back to `finished`; agent review is a button on the
   `finished` question. No new gate kind, the article is completed right away, and the existing
   revert / edit-pass machinery is reused.
2. A new question after the rewrite ("Run the agent review? Yes / No"). Adds a gate kind and one
   more click per pass; the article sits in `needs_input` instead of `completed`.
3. Keep the loop but pass the human requests to the validator. Fixes the undoing, not the cost or
   the "can't see my version" issue. (Passing them to the validator was also dropped from the
   picked approach: the writer's precedence rule is enough.)

## Builder's calls (Claude's proposals, owner can correct)

- A state flag (e.g. `edit_only: bool`) set by `finished_reply` for a typed-feedback pass, read by
  `write_with_feedback` to go to `END` instead of `validator`, and cleared there. Added to the
  `change_topic` reset list. The validator-empty **Override** path is unchanged (rewrite then
  validator), since it happens inside an agent loop.
- New option id `agent_review` ("Review with the agent") on the `finished` question; the reply
  router and the API reply validation accept it. Cancel on `finished` stays refused. Typed text
  on `finished` is always feedback and skips the reply-router model (with an option offered it
  would otherwise go through the router, costing a call and risking a misread).
- A one-rewrite pass leaves `reached_max_feedbacks`, `last_validator_feedback` and
  `kept_validator_feedback` as they were, so the Article View still marks the last agent feedback
  "(not applied)" when the agent stopped at the limit. The agent review pass resets them as the
  human pass does today.
- UI: the chat shows the **Review with the agent** button with the finished question, under the
  existing lock rules (disabled while the article is running). Progress text for the one-rewrite
  pass: "Applying your feedback".
- CLI `drive` shows the new option like any other.

## Non-goals

- No change to stages 1–5 or the first validator loop after writing.
- No history of validator feedback beyond the kept latest one.
