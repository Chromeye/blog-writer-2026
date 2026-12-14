# Blog Agent API

FastAPI app that runs the article graph in-process. Source: `backend/src/blog_agent/api/`. The OpenAPI schema is served at `/openapi.json` (and Swagger UI at `/docs`); the Next.js client is generated from it.

## Run it in dev

Needs Postgres up (`deploy/compose.sh up -d db`) and a filled `.env` (see `.env.example`).

```sh
cd backend && uv run uvicorn blog_agent.api.app:app --reload --port 8000 --workers 1 --timeout-graceful-shutdown 3
```

- **Single worker only.** Runs, the event bus and the run slots live in one process; a second worker would not see the first one's runs.
- **`--timeout-graceful-shutdown 3` is needed.** Without it uvicorn waits for open connections, and an open SSE stream never closes, so the shutdown hook that stops the runs would not run until the browser tab is closed. With it, streams are cut after 3 seconds. Keep it in the compose `command` too.
- **`--reload` restarts the process.** On a file change uvicorn stops the server (open streams are cut after those 3 seconds, then the runs are stopped) and starts it again. An article that is running at that moment ends as failed with "Interrupted by a server restart" and needs Retry (`POST .../retry`). Stop editing code while a long run is going, or run without `--reload`.
- The `app` object is built lazily on first access (uvicorn's import). The `.env` is loaded then, not when the module is imported, so importing `blog_agent.api.app` (tests, tooling) has no side effects.
- `APP_ENV` is `dev` or `prod` and defaults to `dev`. In `dev` CORS allows `http://localhost` and `http://127.0.0.1` on any port (for `next dev`, which moves to 3001+ when 3000 is taken); in `prod` CORS is off (the reverse proxy serves UI and API on one origin). Any other value fails startup.
- `MAX_CONCURRENT_RUNS` (default 2) limits runs using the models at once; further articles show `queued`.

## Frontend

The Next.js client in `frontend/` is generated from this schema. After any API change run `pnpm gen:api` in `frontend/` and commit `openapi.json` and `src/api/schema.d.ts`; the backend test `test_frontend_schema_is_current` fails when they are stale. See `frontend/README.md`.

## Security

Phase 1 has **no authentication**. In the Docker setup the api container publishes no port; only the reverse proxy reaches it, routing `/api/*` to it and answering only allowed client addresses (`docs/deploy.md`). `MONTHLY_SPEND_CAP_USD` limits what any caller can spend. Do not expose port 8000 beyond localhost.

## Endpoints

All paths are under `/api`.

| Method and path | Success | Errors |
|---|---|---|
| `GET /health` | 200 `{"status":"ok"}` | 503 `{"status":"db_unreachable"}` |
| `GET /models` | 200 enabled models (`id`, `label`, `local`, `use_for`) | |
| `GET /companies` | 200 list of company names (the tone-sample folder names, lower case, e.g. `streameye`) | |
| `GET /settings` | 200 | |
| `PUT /settings` | 200 saved settings | 422 (`detail` is a list, as for field validation) |
| `POST /settings/reset` | 200 default settings | |
| `GET /usage?month=YYYY-MM` | 200 month totals and per-model rows (default: current UTC month) | 422 bad month |
| `GET /budget` | 200 `{month, spent_usd, cap_usd, state}` for the current UTC month; `cap_usd` is `null` with no cap; `state` is `none`, `ok`, `warning` (80% or more) or `reached` | |
| `GET /articles?q=&sort=` | 200 `{items, counters}`; `sort` is `date_desc` (default), `date_asc`, `title_asc`, `title_desc` | 422 bad sort |
| `POST /articles` | 201 the new article (the run is started) | 409 monthly budget reached (paid models); 422 unknown company, model problem, empty topic |
| `GET /articles/{id}` | 200 `{article, messages}` | 404 |
| `POST /articles/{id}/reply` | 202 the updated article | 404; 409 not waiting for a reply, already running, or monthly budget reached (paid models, any option but `cancel` and `finish`); 422 reply does not fit the question, or option `cancel` on an article with `completed_at` set |
| `POST /articles/{id}/retry` | 202 the article, queued again | 404; 409 not failed, already running, or monthly budget reached (paid models) |
| `POST /articles/{id}/revert` | 202 the article, queued; it ends `completed` at its last finished version | 404; 409 never finished, already at its finished version, already cancelled, there is no finished version to go back to, or another request is working on it |
| `POST /articles/{id}/cancel` | 200 the cancelled article | 404; 409 already cancelled or completed (`completed_at` set) |
| `DELETE /articles/{id}` | 204 (stops the run, removes thread, row and chat) | 404; 409 another request is working on it |
| `GET /articles/{id}/export.md` | 200 Markdown with front matter, as an attachment (`filename` is ASCII, `filename*` keeps a non-ASCII title) | 404; 409 no article text yet |
| `GET /articles/{id}/events` | 200 `text/event-stream` | 404 |
| `GET /articles/{id}/usage` | 200 list of `{role, model_id, calls, input_tokens, output_tokens, cost_usd}`, one row per step (model role) and model, in pipeline order; edit passes included; `[]` before the first model call | 404 |

**Monthly spend cap.** With `MONTHLY_SPEND_CAP_USD` set (in `.env`; no endpoint changes it), once this month's recorded spend (`llm_calls.cost_usd`, UTC month; Tavily not counted) reaches the cap, create, reply (except options `cancel` and `finish`) and retry answer 409 for an article that uses a paid model (`local: false`), e.g. `"Monthly budget reached ($50.12 of $50.00). Articles using only local models still work."`. The refused reply is not saved. Articles with only local models, revert, cancel, delete and reads are never refused; runs already running finish; a run waiting in the queue is checked again when it gets its slot and fails with the same message.

Revert needs no model (it works even if the article's model was removed from `models.json`) and keeps the abandoned chat lines.

A finished article (`completed_at` set) is never cancelled. During its edit pass a reply with option `cancel` is a 422 (use revert), and free text that the reply router reads as Cancel puts the article back to its finished version, as a revert does (if that fails, the article ends `failed` and revert is the way out).

All 422 responses share FastAPI's shape: `detail` is a list of `{loc, msg, type}`. The 404 and 409 responses have a string `detail`.

A reply body is `{"option": "<option id>", "text": "...", "author": "..."}`: `option` or `text` (or both) is required; `text` is at most 10 000 characters. Free text with no option is feedback. Options come from the article's `pending_interrupt.options`; an option marked `needs_text` also needs `text`.

### Replying: examples

Read what the article is waiting for, then answer with one of its options:

```sh
API=http://localhost:8000/api
ID=<article-id>
curl -sS $API/articles/$ID | jq '.article.pending_interrupt | {kind, message, options}'

# an option
curl -sS -X POST $API/articles/$ID/reply -H 'Content-Type: application/json' -d '{"option": "approve"}'
# free text (plan feedback, or feedback on a finished article: one rewrite, no agent review)
curl -sS -X POST $API/articles/$ID/reply -H 'Content-Type: application/json' -d '{"text": "Shorter introduction."}'
# a finished article: run the agent's review loop (validator ↔ rewrite)
curl -sS -X POST $API/articles/$ID/reply -H 'Content-Type: application/json' -d '{"option": "agent_review"}'
# an option that needs text
curl -sS -X POST $API/articles/$ID/reply -H 'Content-Type: application/json' -d '{"option": "change_topic", "text": "New topic"}'
```

Option ids: `approve`, `change_topic` (needs text), `retry`, `retry_no_thinking`, `lower_cutoff`, `write_anyway`, `one_more_round`, `override` (needs text), `finish`, `agent_review`, `cancel`. Each question offers only some of them; one the question does not offer is a 422. Use `-sS` in `curl` examples: plain `-s` hides errors.

## Event stream

`GET /articles/{id}/events` sends Server-Sent Events:

| Event | Data |
|---|---|
| `snapshot` | `{article, messages}` as in `GET /articles/{id}`. First on every connection, so also after a reconnect. |
| `article` | The full article row after every change. |
| `chat` | One new chat message. |
| `progress` | `{"text": "..."}`: one progress line. |
| `deleted` | `{}`: the article is gone; the stream ends. |

A chat message published while the snapshot is being read can arrive twice, once inside the snapshot and once as a `chat` event. Dedupe chat messages by `id`.

Every 15 seconds without events the server sends the comment `: ping`. If a client falls 256 events behind, the oldest events are dropped; reconnect to get a fresh `snapshot`.

## curl walk-through

```sh
API=http://localhost:8000/api
curl -sS $API/health
curl -sS $API/companies
curl -sS $API/models
```

Create an article (copy `id` from the response):

```sh
curl -sS -X POST $API/articles -H 'Content-Type: application/json' \
  -d '{"topic": "Latest open-source video codecs", "company": "<company>", "author": "<name>"}'
```

Watch it (in a second terminal; `-N` turns off buffering):

```sh
curl -N $API/articles/<article-id>/events
```

When `status` is `needs_input` and `pending_interrupt.kind` is `plan_approval`, `plan_md` holds the plan. Approve it, or send feedback as text to have the plan rewritten:

```sh
curl -sS -X POST $API/articles/<article-id>/reply -H 'Content-Type: application/json' \
  -d '{"option": "approve"}'

curl -sS -X POST $API/articles/<article-id>/reply -H 'Content-Type: application/json' \
  -d '{"text": "Focus more on licensing, drop the hardware section."}'
```

The run then writes and validates by itself. When `status` is `completed`, read the article and export it:

```sh
curl -sS $API/articles/<article-id>
curl -s -OJ $API/articles/<article-id>/export.md
```

Feedback on a completed article starts another editing pass (same reply call, text only):

```sh
curl -sS -X POST $API/articles/<article-id>/reply -H 'Content-Type: application/json' \
  -d '{"text": "Shorten the introduction."}'
```

Other calls:

```sh
curl -sS -X POST $API/articles/<article-id>/retry          # status failed: continue from the last checkpoint
curl -sS -X POST $API/articles/<article-id>/cancel         # not for completed articles (409)
curl -sS -X DELETE $API/articles/<article-id>              # 204
curl -sS "$API/articles?q=codec&sort=title_asc"
curl -sS $API/settings
curl -sS -X PUT $API/settings -H 'Content-Type: application/json' -d '<the object from GET /settings, edited>'
curl -sS -X POST $API/settings/reset
curl -sS $API/budget                                      # spend against the monthly cap
curl -sS "$API/usage?month=2026-12"
curl -sS $API/articles/<article-id>/usage                  # spend per step and model
```

Models are fixed per article when it is created (from the settings at that moment). Changing settings later affects new articles only.

## Tests

`uv run pytest -q` skips the Postgres tests when `TEST_DATABASE_URL` is unset and does not run live tests. Tests marked `live` spend real model tokens and Tavily credit and are skipped unless `RUN_LIVE=1` is set:

```sh
RUN_LIVE=1 uv run pytest -m live tests/api/test_live_api.py -q
```

Never run a bare `pytest -m pg`; use `-m "pg and not live"`.
