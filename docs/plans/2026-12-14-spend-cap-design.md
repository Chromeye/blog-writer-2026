# Monthly spend cap — design

Status: draft for the owner's review (2026-12-14). Part of Plan 4 (deployment), built before the deploy tasks.

## Why

Whoever can reach the API can start article runs, and a run that uses a cloud model costs money. A reverse proxy can limit who reaches the site, but any machine it lets through could still script `curl` calls. A cap in the backend limits that damage, whoever is calling.

## Decisions (owner, 2026-12-14)

1. **Where it is set:** only in `.env`: `MONTHLY_SPEND_CAP_USD`. To change it, edit the file on the host and restart the api. The UI shows the cap but can't change it: a value editable in the UI could also be raised by any script that can reach the API.
2. **What stops:** only work that would use a **paid model** (a `models.json` entry with prices, i.e. `local: false`). Articles whose two models are both local keep working after the cap is reached.
3. **Running articles finish.** The check runs when a request would start or resume a run. A run that is already running or editing carries on, so spend can go over the cap by up to the runs in progress (at most `MAX_CONCURRENT_RUNS`). *Amended at build (final review, 2026-12-14):* the queue is unbounded, so a run that waited in the queue is checked again when it gets its slot and, at the cap, fails with the budget message (Retry once the cap is raised or the month changes).
4. **UI:** Settings shows "spent / cap" for the month, a banner appears at 80% and at 100%, and a refused action says why.

## Behaviour

- **Unset or empty `MONTHLY_SPEND_CAP_USD`:** no cap (today's behaviour). `0` means paid models are always refused. A negative or non-numeric value fails startup, like other bad settings.
- **Month:** the calendar month in UTC, the same window as `GET /api/usage` (`Repo.usage_for_month`).
- **Spent:** the sum of `llm_calls.cost_usd` for the month. **Tavily searches aren't counted** (their cost isn't recorded today).
- **Reached:** `cap is set and spent >= cap`.
- **Paid article:** either of its models (`thinking_model`, `fast_model`) is a paid entry in `models.json`. A new article uses the current Settings models.
  - If a model was removed from `models.json`, today's model check already refuses the call.

### What's refused when the cap is reached

| Call | Refused for a paid article? |
|---|---|
| `POST /api/articles` (create + start) | Yes, before the row is created, so no empty article is left behind |
| `POST .../reply` (any option except `cancel` and `finish`, typed feedback, `agent_review`) | Yes |
| `POST .../reply` with `{"option": "cancel"}` or `{"option": "finish"}` (Finish the article as is) | No (no model call; `finish` added at build) |
| `POST .../retry` | Yes |
| `POST .../revert` (Keep previous version) | No (makes no model call) |
| `POST .../cancel`, `DELETE`, every `GET`, SSE | No |
| `PUT /api/settings` | No (picking a local model is how to keep working) |

A refusal is **HTTP 409** with a string `detail`, as the other 409s are. Example: `"Monthly budget reached ($50.12 of $50.00). Articles using only local models still work."` The article is left as it was: its pending question stays and the reply isn't saved to the chat. The user can try again after the cap is raised or the month changes.

- **Where the check lives:** one helper, `budget.check_paid_call(repo, models, cap, model_ids)`. It's called by `create_article` before the row is created, and by `RunManager.reply` (when the option isn't `cancel`) and `RunManager.retry` after the "already running" checks, before anything is written. It raises a new `BudgetReached(Conflict)` that the API already turns into a 409.
- **Races:** two requests that check at the same moment can both pass. That's accepted: the overshoot is bounded by decision 3.

### New endpoint: `GET /api/budget`

```json
{ "month": "2026-12", "spent_usd": 41.30, "cap_usd": 50.0, "state": "warning" }
```

`cap_usd` is `null` when no cap is set. `state` is one of:
- `none`: no cap.
- `ok`: below 80%.
- `warning`: 80% or more.
- `reached`: the cap is reached.

The 80% threshold is fixed in code. The UI regenerates its client with `pnpm gen:api`.

## UI

Following DESIGN.md tokens. The amber and red banners reuse the existing warning and error colours.

- **Settings:** a "Monthly budget" row: `$41.30 of $50.00 this month`, with the note "Set by the administrator (MONTHLY_SPEND_CAP_USD)". With no cap: "No monthly cap set".
- **Banner** on Home, New Article and Article View, under the header:
  - `warning`: amber, "80% of this month's budget used ($41.30 of $50.00)."
  - `reached`: red, "Monthly budget reached. Articles using cloud models are paused until next month; local-model articles still work."
- **New Article:** when `reached` and a Settings model is paid, Start is disabled with that sentence next to it.
- **Paid article waiting for input (`reached`):** Reply/Submit and the option buttons (except Cancel) are disabled, with the same sentence in the action bar. Retry is disabled the same way. Keep previous version, Cancel and Delete are unchanged.
- **Fetching:** the budget is fetched on page load and refetched after any article call, so the banner updates when an article finishes. If a 409 arrives anyway, its `detail` is shown as the error, as today.

## Tests

- **Backend:**
  - Cap parsing (unset, empty, 0, negative, text).
  - `GET /api/budget` in all four states.
  - Refusal for create, reply, retry on a paid article at the cap.
  - Each allowed call still works at the cap: reply-cancel, revert, cancel, delete, local-only article.
  - The refused reply isn't saved and the pending question is unchanged.
  - A queued or running run isn't stopped.
  - Month boundary (spend from last month doesn't count).
- **Frontend:**
  - Banner states.
  - Settings row.
  - Start disabled for paid models at `reached` but enabled for local ones.
  - Reply controls disabled at `reached` for a paid article.

## Docs

- `.env.example` gets `MONTHLY_SPEND_CAP_USD`.
- `docs/api.md` gets the endpoint and the 409.
- `CLAUDE.md` gets the build notes.
- DESIGN.md gets the banner states.
- **Separately (owner):** budget alerts at the providers (AWS Budgets for Bedrock, a monthly budget on the OpenAI project) as a second line of defence. These are console settings, not code.
