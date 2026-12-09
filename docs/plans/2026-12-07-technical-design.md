# Chromeye X · Blog Agent — Technical design (Phase 1)

Status: **approved** by the owner, 2026-12-07 (Phase 1 technical design).
Reads with: `CLAUDE.md` (Phase 1 decisions, stages, failure handling), `functionality_overview.md`, `docs/design/DESIGN.md` (UI).

## 1. Intent

Turn the LangGraph notebook prototype into an internal web app that the owner and 2–3 colleagues use from the office LAN. They start an article, watch progress, approve the plan, answer the agent when something goes wrong, and keep editing finished articles through a chat. Runs must survive restarts, several people must be able to run articles at once, and each step's model must be swappable (local RTX 4090 now, cloud later).

### Goals
- Same graph shape, prompts, loops and limits as the notebook. This is a refactor, not a rewrite.
- Every human touchpoint from CLAUDE.md "Phase 1 decisions" goes through `interrupt()` and the chat panel.
- Live stage/progress in the UI. A closed browser tab never stops a run.
- One `docker compose up -d` on the office Docker host, behind the existing Caddy.
- Nothing office-specific in the repo (IPs, hostnames, keys, tone samples), so it could be open-sourced later.

### Non-goals (Phase 1)
- Accounts, auth, permissions. LAN only, shared list, author is free text.
- Securing the network link to the local model server (separate project, out of scope).
- Publishing to a CMS. Output is Markdown (view + download).
- "Start Research" topic proposals (Phase 2).
- Horizontal scaling, HA. One host, one API process.

### Anti-goals
- A run that silently dies: every failure ends visible in the UI as "Needs input", "Failed at <stage>" or "Cancelled", never stuck on a spinner.
- Model thrashing on the local model server because two roles point at different models by default.

## 2. Approaches considered

| | Approach | Trade-off | Outcome |
|---|---|---|---|
| A | **Next.js UI + FastAPI running the graph + Postgres**, behind Caddy | Most work; best multi-user state, review workflow and fidelity to DESIGN.md | **Chosen** (owner picked Next.js over Vite SPA) |
| B | NiceGUI / Python-only UI | Fastest; weak multi-user live state, hard to match DESIGN.md | Rejected by owner |
| C | LangGraph Agent Server + React | Threads/runs/interrupts/streaming built in | Dropped: standalone self-hosting needs a LangSmith license + Redis; poor fit for an internal tool that may go open source |

Within A, Vite SPA served by FastAPI was recommended for fewer moving parts; the owner chose Next.js. One Next container per app (built from a reusable Dockerfile template) rather than a shared multi-app Node container, so apps deploy and upgrade independently.

## 3. Architecture

```
browser ── http://blog.internal ──► Caddy (existing, office Docker host, network "proxy")
                                     ├── /api/*  ──► api  (FastAPI + LangGraph, 1 process)
                                     └── /*      ──► web  (Next.js standalone)
api ──► db (Postgres: checkpoints + app tables)          [stack-private network]
api ──► local OpenAI-compatible model server (today: an RTX 4090); optional cloud models
api ──► Tavily API, crawl farm relay, LangSmith (optional)  [internet egress]
```

- UI and API share one origin, so no CORS in production and the SSE stream goes straight from FastAPI to the browser. Next never relays the stream.
- The graph runs **inside the API process** as background asyncio tasks, not inside HTTP requests.
- **Single uvicorn worker** is a hard requirement: the run registry and event fan-out are in-process. Fine for 3–4 users; documented in the compose file.

## 4. Repo layout

```
backend/
  pyproject.toml                # uv, Python 3.12, ruff, pytest
  src/blog_agent/
    config.py                   # pydantic-settings: env vars only
    llm/
      registry.py               # models.json + role → model resolution
      providers/                # openai_compatible.py, anthropic.py, make_adapter()
      invoke.py                 # the single LLM call wrapper (empty-output handling)
    research/
      tavily.py                 # tavily_search_multiple
      crawl_farm.py             # from modules/consolidate_docs.py (see §6)
      text.py                   # html_to_text, clean_text, is_bad, normalize_title, format_docs
    tone.py                     # tone-sample loading (from write())
    graph/
      state.py                  # TypedDict states + reducers
      context.py                # RunContext (ConfigParams + models + chat history access)
      prompts.py                # prompts moved verbatim from the notebook
      nodes/research.py         # start_research, series_queries, query_select, tavily_searcher, deep_researcher
      nodes/writer.py           # analyser, write_check, write
      nodes/validator.py        # validator, write_with_feedback
      nodes/hitl.py             # interrupt helpers, reply router, finished node
      build.py                  # build_graph(checkpointer) -> compiled graph
    runs/
      manager.py                # start / resume / retry / cancel, concurrency limit
      events.py                 # per-article in-memory pub/sub for SSE
      stages.py                 # node name → UI stage mapping
    db/
      models.py, repo.py        # SQLAlchemy 2 (async) tables
      migrations/               # Alembic
    api/
      app.py                    # FastAPI app, lifespan (pool, checkpointer.setup(), restart recovery)
      articles.py, settings.py, health.py
  tests/
frontend/                       # Next.js (App Router, TypeScript)
deploy/
  docker-compose.yml
  .env.example
  Caddyfile.snippet
  backup.sh
docs/
```

- `modules/consolidate_docs.py` moves into `research/crawl_farm.py`; the `modules/` folder goes away.
- The notebook stays out of git (outputs contain internal hosts and research content). Add it to `.gitignore`. Builder may commit an output-stripped copy under `docs/reference/` if useful.
- `.gitignore` also covers `.env`, `.DS_Store`, `data/`, `node_modules`, `.next`, `__pycache__`, `.venv`.

## 5. Graph changes (notebook → package)

Keep the topology:
`START → start_research → (Send) series_queries → query_select → tavily_searcher → writer_graph → appraiser → graph_validator`,
writer subgraph `analyser ↔ deep_researcher → additional_search`, `analyser → write_check → write`,
validator subgraph `validator ↔ write_with_feedback`.

### 5.1 Mechanical changes
- States become `TypedDict` (`ResearcherState` currently subclasses `dict`). Keep `queries_reducer` and `docs_reducer`. `ValidatorState.result_docs` gets `docs_reducer` too.
- Add to the main state and pass through subgraphs: `chat_history: list[ChatTurn]` (human/agent turns, see §8), `human_feedback: str`, `research_round: int`.
- Fix `start_research` typo (`"cysles"`).
- All nodes become `async` and call models only through `llm.invoke` (§7). No module-level `llm`/`llm_base`/`today`; `today` is computed per call.
- `deep_researcher` switches from `split("::")` to structured output (a `ResearchQueries` model like `QuerySelection`). `series_queries` too.
- `write` gets tone samples from `tone.py` (§6), not a hard-coded path.
- `write`, `write_with_feedback` and `analyser` prompts get the chat history appended as extra context ("Notes from the editor in chat:"), as decided in CLAUDE.md.
- `format_docs` gains a per-document character cap (`max_doc_chars`, setting, default 12 000) so prompts fit the 4090's KV cache. Smarter trimming/summarising is later work.
- `ConfigParams` becomes the run context (`context_schema`), built from Settings at run start (§9). Existing defaults are the Settings defaults: `max_queries=3, max_results=2, max_selected_queries=3, query_researchers=3, max_cycles=3, doc_relevance_cutoff=0.5, max_feedback_cycles=2`, `instructions` text unchanged, plus `word_target=2000`, `max_doc_chars`.

### 5.2 Human-in-the-loop points

All `interrupt()` calls use one payload shape so the API and UI handle them generically:

```python
{
  "kind": "plan_approval" | "recoverable_failure" | "validator_empty" | "finished",
  "stage": 1..6,
  "message": "Agent text shown in chat",
  "options": [{"id": "approve", "label": "Approve plan", "primary": true}, ...],
  "details": {...}   # kind-specific: plan markdown, cutoff stats, best results, last draft, etc.
}
```

Resume value is always `{"option": "<id>" | None, "text": "<free text>" | None}`. When only free text arrives, a **reply router** (fast model, structured output) maps it to one of the offered option ids or to `"feedback"`, as `functionality_overview.md` asks ("Router model should decide based on the human input"). The human's text is appended to `chat_history` in every case.

| Interrupt | Where | Options → next step |
|---|---|---|
| Plan approval | In `analyser` after a plan is produced, before `write_check` | `approve` → `write_check`; `feedback` (text) → regenerate the plan with the feedback, interrupt again; `cancel` |
| No feasible queries | `series_queries` / `query_select` (replaces the ValueError) | `change_topic` (text = new topic) → `start_research`, reset `cycles`; `retry`; `cancel` |
| Not enough relevant articles | `tavily_searcher` | `change_topic`; `retry`; `lower_cutoff` (cutoff −0.1, floor 0.1, stored in state as override); `cancel` |
| All results walled/empty | `tavily_searcher` | `change_topic`; `retry`; `cancel` |
| Max cycles, no article | `appraiser` | `write_anyway` → back to `analyser` with `force_plan=True` (must plan from the material it has, no questions), then the normal plan approval; `one_more_round` → `start_research` with the round limit +1 for this thread; `change_topic`; `cancel` |
| Empty LLM output after retry | `analyser`, `write`, research nodes | `retry`; `retry_no_thinking`; `cancel` |
| Validator empty output | `validator` | `retry_no_thinking`; `override` (text = human feedback → `write_with_feedback`); `finish` → completed |
| Finished | new `finished` node after `graph_validator` | free text → human feedback pass (below); no options needed |

**Where interrupts live (planning refinement).** On resume LangGraph re-runs the interrupted node from its first line, so a node that searches or calls a model before `interrupt()` would repeat that work and might take a different path. So nodes never call `interrupt()` themselves: a node that needs the human stores a `pending` question in state and routes to a **gate node** (`main_gate`, `writer_gate`, `validator_gate`, one per graph). The gate calls `interrupt(pending)`, resolves the reply (button or routed free text) and hands it to a handler for that question kind, which returns the `Command` (including `Command.PARENT` when a choice inside a subgraph must jump to `start_research`). **Cancel** raises `RunCancelled` from the gate; the run manager marks the article cancelled.

**One research counter.** `research_round` (1-based) replaces `cycles` and also counts the writer's inner `analyser → deep_researcher` loop, which is unbounded in the prototype. When `research_round` reaches `max_cycles` (+ any `one_more_round` bonus), no more research happens and the max-cycles question is asked.

**Human feedback after completion (stage 6).** Builder's note on CLAUDE.md "No new node is needed": the decided behaviour (resume the same thread at `write_with_feedback` with article + plan + sources + human feedback, reset `feedback_cycles`, validate, mark completed again) is kept. To get there cleanly the main graph ends in a small `finished` node that marks the article completed and calls `interrupt(kind="finished")`. A reply resumes it, it sets `human_feedback`, resets `feedback_cycles=0`, appends to `chat_history`, and does `Command(goto="graph_validator")`. The validator subgraph's `START` becomes conditional: `human_feedback` present → `write_with_feedback` (which merges human feedback with any validator feedback and clears `human_feedback` after use), otherwise → `validator`. Then it flows back to `finished`. The thread therefore never terminates while an article is editable, and "Edit article" in Article View is the same resume call. This avoids `update_state` forks, which make history and the "Retry from last checkpoint" button harder to reason about.

### 5.3 Invariant failures
Unchanged `raise`s (list in CLAUDE.md). The run manager catches the exception, records `failed_stage` and the message, and the UI offers **Retry from last checkpoint** = `graph.ainvoke(None, config)` on the same thread (re-runs the failed node from the last saved state).

## 6. Research layer and data

- **Crawl farm client** (`research/crawl_farm.py`): relay URL from `CRAWL_FARM_URL`, key from `CRAWL_FARM_KEY`, both read when the client is constructed (not at import, so the app can start and report a clear error). Async `aiohttp` client kept; `print`s become logging. One failed page never fails the search: the doc is marked (`farm_status: error`) and uses Tavily's `raw_content` instead, the same fallback as a login-walled or too-short page (`farm_status: walled`). A doc is dropped only when the Tavily text is bad too.
- **Tavily**: `TAVILY_API_KEY`. Same `topic="news"` behaviour, score cutoff and title dedupe.
- **Tone samples**: read from `TONE_SAMPLES_DIR` (a read-only volume on the host, not in git). Layout `TONE_SAMPLES_DIR/<company-slug>/*.md`, falling back to `TONE_SAMPLES_DIR/default/` when a company has no folder. Today's `data/streameye_blog/*.md` becomes `streameye/`. Five random samples per write, as now. Confirmed by the owner: each company uses its own samples; Streameye's exist, the owner is adding Chromeye's. Samples are normalised to title + body before they reach the prompt, because Streameye keeps the title in the file name and Chromeye inside the Markdown (front matter `title:` → first `# ` heading → file name, in that order).
- **Companies** for the dropdown come from Settings (default list `Chromeye`, `Streameye`), not code.

## 7. Models

### 7.1 Principle: private intelligence by default
The whole stack must run on **any local OpenAI-compatible server** (llama.cpp / llama-swap, vLLM, Ollama, LM Studio, ...), so an office can run it without any cloud model. Nothing in code or docs assumes a particular server. Cloud models are optional entries in the same registry.

### 7.2 Registry (`models.json`)
`MODELS_FILE` points at a JSON file (not in git; `deploy/models.example.json` is). It is read once at startup: adding or removing a model means editing the file and restarting or rebuilding the app. No adding or removing models at runtime in Phase 1. String values may use `${VAR}`, expanded from the environment, so URLs and keys stay in `.env`.

Every field, its type, default and possible values, the startup checks and the full example file are in **`docs/models-json.md`**. One entry:

```json
{
  "models": [
    {
      "id": "local-qwen",
      "label": "Qwen 3.8 27B 4-bit · local GPU",
      "provider": "openai_compatible",
      "base_url": "${LOCAL_LLM_URL}",
      "model": "Qwen3.8-27B-AWQ-INT4",
      "api_key_env": "LOCAL_LLM_KEY",
      "local": true,
      "thinking_control": "chat_template_kwargs"
    }
  ]
}
```

The example file also carries OpenAI, Claude API and Claude-on-Bedrock entries with `"enabled": false`. Unknown fields are an error, so a typo fails at startup rather than being ignored.

`thinking_control` says how "thinking off / on" is expressed for that model, because every server does it differently:

| Value | Request change for "thinking off" | Typical servers |
|---|---|---|
| `chat_template_kwargs` | `extra_body={"chat_template_kwargs": {"enable_thinking": false}}` | llama.cpp / llama-swap, vLLM, SGLang with Qwen-style templates |
| `reasoning_effort` | `reasoning_effort=effort_fast` | OpenAI reasoning models; servers that mirror that field |
| `anthropic_effort` | adaptive thinking with `output_config.effort=effort_fast` (current Claude models don't allow thinking fully off) | Claude (API or Bedrock) |
| `none` | nothing; the model has a single mode | non-thinking models, servers without a switch |

Which value fits Ollama or LM Studio depends on the server version and model; the example file documents what was tested.

### 7.3 Provider adapters
`llm/providers/` has one small adapter per `provider`, all with the same interface (`async generate(messages, *, schema, thinking) -> LLMResult(text, parsed, stop)`), where `stop` is normalised to `complete | length | refusal | other`. `make_adapter(entry)` picks one by `provider`.

- `openai_compatible`: `langchain_openai.ChatOpenAI`. Covers every local server and OpenAI direct. Maps `finish_reason` `stop` → complete, `length` → length, `content_filter` → refusal.
- `anthropic`: the `anthropic` SDK (async client for `platform: api`, the SDK's Bedrock client for `platform: bedrock`). Streams every call and reads the final message, so long generations don't time out. System prompt goes in the separate `system` field; no `temperature`; structured output through the SDK's structured-outputs support (pydantic schema). Maps `stop_reason` `end_turn` → complete, `max_tokens` → length, `refusal` → refusal. Prompt caching is left for later: each node has its own system prompt, so the sources block is not a shared prefix today.

Nodes never see which provider ran. LangSmith tracing wraps both.

### 7.4 Roles
Internally every call names a role: `query_gen` (series_queries, deep_researcher), `query_select`, `router` (reply router), `analyser` (analyser, write_check), `writer` (write, write_with_feedback), `validator`. Phase 1 Settings expose two choices as designed: **thinking model** → analyser, writer, validator; **fast model** → query_gen, query_select, router. The writer runs on the thinking model with thinking off (2026-12-09: the local model spent its whole thinking budget before writing any of the article). Both default to the first `local` model listed for that slot (from `use_for`), the fast one with thinking off. Cloud models are marked as such in the dropdown, since choosing one sends the sources and drafts to that provider. Pointing both at the same local model means the server never has to swap models (servers such as llama-swap or Ollama load one model at a time unless configured otherwise). The Settings screen shows a one-line note when two different local models are chosen ("may cause model reloads on the GPU").

### 7.5 The one LLM call wrapper (`llm/invoke.py`)
`await call_llm(role, messages, *, schema=None, thinking=None, ctx)`:
1. Resolve role → model entry + thinking flag from the run context; pick the adapter.
2. Call the adapter.
3. If the text is empty, a structured parse failed on empty output, or `stop == "length"`: log it, emit a progress event ("model ran out of room thinking, retrying without thinking"), retry once with thinking off (per `thinking_control`).
4. If still empty: raise `EmptyLLMOutput(role, node)`. `stop == "refusal"` raises `LLMRefusal`, handled like empty output.

The same check covers cloud reasoning models, which can also spend the whole token limit on reasoning. Nodes catch `EmptyLLMOutput` and turn it into the interrupts in §5.2. Transport errors (model server unreachable, timeouts) are not retried beyond the client's own retry setting; they surface as "Failed at <stage>" so "Retry from last checkpoint" is the recovery.

### 7.6 Concurrency
`MAX_CONCURRENT_RUNS` (env, default 2) is an asyncio semaphore around active graph execution. Further runs show "Queued" in the list. Waiting at an interrupt does not hold a slot.

## 8. Persistence

Postgres 17 (pinned tag), one database, two kinds of tables:

**LangGraph checkpoints** via `langgraph-checkpoint-postgres` `AsyncPostgresSaver` (`setup()` on startup). One thread per article: `thread_id = article.id`.

**App tables** (Alembic migrations, run on API startup):

- `articles`: `id` (uuid), `title`, `topic`, `company`, `author`, `status`, `stage` (1–6), `research_round`, `pending_interrupt` (jsonb, the current interrupt payload or null), `failed_stage`, `error`, `plan_md`, `article_md`, `last_feedback_md`, `word_count`, `sources` (jsonb: title, url, score), `edit_round`, `created_at`, `updated_at`, `completed_at`.
  Denormalised from graph state on every update so the list, Article View and download never need to read checkpoints.
- `chat_messages`: `id`, `article_id`, `role` (`agent` | `user` | `system`), `author` (free text), `text`, `options` (jsonb), `chosen_option`, `created_at`. The UI's source of truth for the chat. Also mirrored into graph `chat_history` (text only) when a reply resumes the graph.
- `settings`: single row, jsonb: models per choice, word target, ConfigParams values, `max_doc_chars`, companies. The run context is rebuilt from Settings every time the manager starts, resumes or retries a thread, so changes apply from the next step a run takes (in practice: new runs, replies and human-feedback passes).

**Title vs topic**: the New Article form has one text field, the topic. `title` starts equal to the topic and is replaced by the article's first H1 when the first draft is written (builder's call).

**Status values** (`articles.status`): `queued`, `researching`, `needs_input` (with `pending_interrupt.kind`), `writing`, `validating`, `completed`, `editing`, `failed`, `cancelled`. List counters: total, and "in progress" = everything except `completed`, `failed`, `cancelled`. Completed → editing → completed as in CLAUDE.md.

**Restart recovery**: on API startup, articles in `queued`/`researching`/`writing`/`validating`/`editing` have no live task. Mark them `failed` with `error="Interrupted by a server restart"` and `failed_stage` = current stage, so "Retry from last checkpoint" resumes them. `needs_input` articles need nothing: their interrupt is in the checkpoint.

**Backups**: nightly `pg_dump` via `deploy/backup.sh` (cron on the host), dated, 7 kept, copied off-host. Restore tested once before colleagues use it.

## 9. Run manager and streaming

`runs/manager.py` owns one `asyncio.Task` per running article:

- `start(article)`: create article row, build context from Settings, `graph.astream(input, config={"configurable": {"thread_id": id}}, context=ctx, stream_mode=["updates", "custom"], subgraphs=True)`.
- `resume(article, reply)`: `Command(resume=reply)` on the same thread.
- `retry(article)`: `astream(None, config)` from the last checkpoint.
- `cancel(article)`: cancel the task if running; if waiting at an interrupt, resume with `{"option": "cancel"}`; mark cancelled.

Each stream chunk is mapped by `runs/stages.py` (node name, incl. subgraph namespace → UI stage, research round) and turned into: a DB update on `articles`, and an event on the article's in-memory channel. Nodes also emit custom progress events with `get_stream_writer()` (e.g. "found 6 sources", "validator cycle 1 of 2"). When the stream ends with an `__interrupt__`, the payload is stored in `pending_interrupt`, an agent chat message with the options is written, and status becomes `needs_input` (or `completed` for `kind="finished"`).

**Stage mapping**: `start_research`, `series_queries`, `query_select`, `tavily_searcher`, `deep_researcher`, `additional_search` → 1 (round = `cycles + 1` / writer-loop count); plan-approval interrupt → 2; `write_check`, `write` → 3; `validator`, `write_with_feedback` → 4; end of validator loop → 5; `finished` → 6.

## 10. API

All under `/api`, JSON. FastAPI with Pydantic models; OpenAPI used to generate the frontend's TypeScript types (`openapi-typescript`).

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/articles?q=&sort=` | List + counters (total, in progress) |
| POST | `/api/articles` | `{title, company, author}` → create + start run; returns article |
| GET | `/api/articles/{id}` | Snapshot: article row, chat messages, pending interrupt |
| GET | `/api/articles/{id}/events` | **SSE.** First event = full snapshot, then `stage`, `progress`, `plan`, `draft`, `feedback`, `chat`, `interrupt`, `status`, `error`. Heartbeat comment every 15 s |
| POST | `/api/articles/{id}/reply` | `{option?, text?, author?}` → resume the pending interrupt (409 if none and not completed) |
| POST | `/api/articles/{id}/retry` | Retry from last checkpoint (only when `failed`) |
| POST | `/api/articles/{id}/cancel` | Cancel |
| GET | `/api/articles/{id}/export.md` | Markdown download (front matter: title, date, author, company, sources) |
| GET/PUT | `/api/settings` | Shared settings; `POST /api/settings/reset` |
| GET | `/api/models` | Enabled models from `models.json` (id, label, local, use_for) for the Settings dropdowns |
| GET | `/api/health` | DB + checkpointer OK; model servers' reachability reported, not required |

Reconnect: the browser's `EventSource` reconnects on its own; each new connection starts with a snapshot, so no event IDs/replay are needed.

## 11. Frontend

- Next.js (current stable, App Router, TypeScript), `output: "standalone"`. Pages are client components fed by the API; no Next API routes or server actions talk to the graph.
- Styling: Tailwind CSS with DESIGN.md tokens as CSS variables/theme. Fonts Space Grotesk + Source Sans 3 via `next/font/google` (downloaded at build time, served locally, so no runtime Google calls from the LAN).
- Data: TanStack Query for REST; native `EventSource` hook per open article that patches the query cache.
- Markdown: `react-markdown` + `remark-gfm` for plan, drafts, article.
- Routes: `/` Home · `/articles/new` · `/articles/[id]` (New Article screen in all its states) · `/articles/[id]/view` (Article View, Edit article opens the same chat) · `/settings`.
- Build order per DESIGN.md: shell + Home, New Article states (researching, plan, failure, writing, validator HITL, completed, failed), Article View, Settings.
- Author name: free text on the article form, remembered in `localStorage` and sent with chat replies.
- Dev: `next dev` with `NEXT_PUBLIC_API_BASE=http://localhost:8000`, FastAPI allows that origin only when `APP_ENV=dev`.

## 12a. Local development (Mac + OrbStack) — Phase 1 target

Development and acceptance happen on the owner's Mac with OrbStack as the Docker engine. Migration to the office Docker host (§12) comes after the owner is happy with how it works.

- **Day to day:** only `db` runs in OrbStack (`docker compose up db`). API runs natively (`uv run uvicorn ... --reload`, port 8000), UI runs natively (`next dev`, port 3000), browser → API directly with dev-only CORS (§11). No Caddy.
- **Full-stack check before migrating:** `docker compose --profile local up` builds and runs `db`, `api`, `web` plus a small `caddy` service (profile `local` only) using the same `Caddyfile.snippet` as the office, so proxy and SSE behaviour is tested before it reaches the office host. Reached via OrbStack's `*.orb.local` names or `localhost:8088`.
- The Mac reaches the local model server through `LOCAL_LLM_URL` in `.env`; only that value differs between locations.

## 12. Deployment (office Docker host) — after local acceptance

`deploy/docker-compose.yml`, project name `blog-agent`:

- `db`: `postgres:17.x` pinned, named volume `blog_pgdata`, healthcheck, private network only.
- `api`: built from `backend/Dockerfile` (python:3.12-slim + uv), `uvicorn blog_agent.api.app:app --workers 1`, env from `.env`, read-only mounts for `models.json` and tone samples, networks: private + `proxy` (alias `blog-agent-api`).
- `web`: built from `frontend/Dockerfile` (node LTS alpine, standalone output), networks: `proxy` (alias `blog-agent-web`).
- All: `restart: unless-stopped`, json-file logs capped (10m × 3).
- `proxy` is `external: true` on the office host. Locally, a compose override (`docker-compose.local.yml`) or a one-time `docker network create proxy` in OrbStack covers it, so the same file works in both places.

**Caddy** (existing container on the host, part of another compose stack), one-time manual steps on the host, not done by this repo:
1. `docker network create proxy`; add `proxy` to the Caddy service's networks; recreate Caddy.
2. Add the block from `deploy/Caddyfile.snippet`:
   ```
   http://blog.internal {
     handle /api/* { reverse_proxy blog-agent-api:8000 }
     handle        { reverse_proxy blog-agent-web:3000 }
   }
   ```
   While testing without DNS, the same block on a spare port (`:8088`), which also needs that port published on the Caddy container. Plain HTTP on the LAN (no ACME for internal names).
3. Later, optionally move Caddy to its own stack on `proxy`, keeping its `caddy_data` volume so existing certificates survive.

**DNS name**: `blog.internal` recommended over `blog.writer` (`.internal` is reserved for private use, `.writer` is not).

**`.env.example`** (blank values, source noted per line): `POSTGRES_PASSWORD`, `DATABASE_URL`, `LOCAL_LLM_URL`, `LOCAL_LLM_KEY`, `MODELS_FILE`, cloud keys only if used (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, AWS credentials for Bedrock), `TAVILY_API_KEY`, `CRAWL_FARM_URL`, `CRAWL_FARM_KEY`, `TONE_SAMPLES_DIR`, `MAX_CONCURRENT_RUNS`, `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, `APP_ENV`.

**Network requirements** for the host: LAN → nothing special; outbound to the local model server, Tavily, the crawl relay, LangSmith if tracing is on.

## 13. Testing

- Backend: pytest + pytest-asyncio. LLMs replaced by fake chat models through the registry (scripted responses, including empty content / `finish_reason="length"`). Tavily and crawl farm behind small interfaces with fakes.
- Graph tests cover: happy path to plan interrupt → approve → finished; every recoverable failure and each of its options; empty-output retry then interrupt; validator loop limits; human feedback pass resets `feedback_cycles`; cancel; invariant failure → retry from checkpoint. Run against a real Postgres checkpointer (testcontainers or the compose `db`), since resume behaviour is the point.
- API tests: httpx `AsyncClient`, SSE snapshot + events, reply/retry/cancel status codes, restart recovery.
- One opt-in live smoke test (`-m live`) against the configured local model server + Tavily.
- Frontend: typecheck + lint in CI; a Playwright smoke test of the main flow against the fake-LLM backend is nice to have, not required for Phase 1.

## 14. Decisions taken by the designer (check these)

1. Plan approval is approve / feedback-and-regenerate only; **no direct editing of the plan text** in Phase 1 (CLAUDE.md open question 1). Easy to add later as a third option that resumes with the edited text.
2. Output is **Markdown only** (view + `.md` download), CLAUDE.md open question 7.
3. **Tone samples per company folder** with a default fallback. Confirmed by the owner (Chromeye samples to be added).
4. Notebook kept out of git.
5. `finished` node holds the stage-6 interrupt (see §5.2).
6. `lower_cutoff` steps 0.1, floor 0.1; `one_more_round` raises `max_cycles` by 1 for that thread only.
7. Max 2 concurrent runs by default.
8. SQLAlchemy 2 + Alembic for app tables; psycopg 3 pool shared with the checkpointer.
9. LangSmith tracing stays optional: on only when `LANGSMITH_API_KEY` is set in `.env`. Note that tracing sends prompts (sources, plans, drafts) to LangSmith's cloud.
10. The `.internal` DNS name, and Caddy joined to a shared `proxy` network (§12).

## 15. Left to the builder
Exact library versions (pin current stable at build time), component structure in the frontend, prompt wording for the reply router, the Markdown front-matter format, log format, and how the "researching" state lists sources found so far (DESIGN.md leaves it undrawn).
