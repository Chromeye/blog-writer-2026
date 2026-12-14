# Chromeye X · Blog Agent (working name: Blog Writer 2026)

LangGraph pipeline that researches a topic, plans a blog article, writes it, and validates it. It's a working notebook prototype today. The goal is an app that runs on office infra and is used by the owner plus 2–3 colleagues, with human review of the article plan and a choice of models per step (local RTX 4090 or cloud). The product is branded **Chromeye X** (Chromeye's AI-products offshoot) / **Blog Agent**. It's used internally, and the repo is **public** on GitHub (`Chromeye/blog-writer-2026`, MIT licence). Keep secrets, office hostnames/IPs, network and home/office infrastructure details and client-specific content out of everything committed: code, config defaults, docs and commit messages. Those go in `.env` or the git-ignored `CLAUDE.local.md`.

## Status (as of 2026-12-11)

- **Technical design approved** (2026-12-07): `docs/plans/2026-12-07-technical-design.md`. It is the source of truth for stack, repo layout, graph changes, interrupts, API, persistence and deployment. Read it before planning or building.
- Git repo on `main`. The notebook `Various_Coding_Tests_Misc (1).ipynb` and `modules/` are local only and git-ignored: the notebook's outputs and `modules/consolidate_docs.py` contain internal hosts. `modules/consolidate_docs.py` is ported into the package with its relay URL and key read from `.env`.
- Phase 1 scope is in `functionality_overview.md`. A Phase 1 wireframe is in Penpot: file "The Inhouse Blog Writer", page `main-list`, boards Home, New Article, Article View, Settings, Filter Selections. Layout and spacing are indicative, not exact. Read it through the Penpot MCP if it's connected.
- Stages, human checkpoints and error handling are **decided**. See "Phase 1 decisions" below.
- **UI design draft is done** (2026-12-07): `docs/design/DESIGN.md` (tokens, layout, every screen and state) and `docs/design/mockups/*.dc.html` (markup reference, not runnable on their own). Visual source of truth: https://claude.ai/artifact/4RhPufNFcfPp8WitPpzcZ3. Follow DESIGN.md for colours, type and states. Penpot stays as wireframing only.
- The notebook ran on a remote Jupyter server (Python 3.10), not this Mac. Details in `CLAUDE.local.md`.
- `modules/consolidate_docs.py` (crawl-farm client) is here now. Tone samples are here too, git-ignored: `blog_samples/chromeye/` (43, title in front matter) and `blog_samples/streameye/` (46, title in the file name). Point `TONE_SAMPLES_DIR` at `blog_samples/`.
- Phase: **Plan 1 (graph package + CLI) approved by the owner on 2026-12-08** after three review comments, now in the plan (`docs/plans/2026-12-07-plan-1-graph-package.md`, 14 tasks): (1) a failed crawl-farm fetch is marked (`farm_status`) and falls back to Tavily `raw_content`, like a walled page; (2) models come from a JSON file (`MODELS_FILE`, `models.json`) read at startup, field guide with every possible value in `docs/models-json.md`, no refusal fallback (owner: keep it simple), with two providers, `openai_compatible` (local or OpenAI) and `anthropic` (Claude API or Bedrock, new Task 7); (3) tone samples are normalised to title + body (Streameye: title in the file name; Chromeye: title inside the Markdown). **Plan 1 is built** (2026-12-08, merged to `main`): `backend/` package `blog_agent` (graph, gates/interrupts, LLM wrapper with OpenAI-compatible and Anthropic/Bedrock adapters, Postgres checkpointer) and the `blog-agent` CLI (`run`, `resume`). 330 tests (incl. Postgres resume); live smoke against Tavily, crawl farm and the local model passed. Plan-time decisions changed during the build are recorded in the code and in "Build notes for Plan 2" below. Next: "Next steps" at the bottom.
- **Plan 2 (API + run manager + app tables) is built** (2026-12-09, merged to `main`): 498 tests pass (live tests are skipped by default; count as of 2026-12-10). New in `backend/src/blog_agent/`: `db/` (migrations, app tables, `Repo`), `runs/` (`RunManager`, event bus, stages, settings), `api/` (FastAPI app, endpoints, SSE stream). Dev run and `curl` walk-through: `docs/api.md`. Next: Plan 3 (Next.js UI), see "Next steps".
- **Plan 3 (Next.js UI) approved by the owner on 2026-12-10**: `docs/plans/2026-12-10-plan-3-nextjs-ui.md` (13 tasks + 11a). Review changes: pnpm; confirm popovers, not `window.confirm`; server components for layout/shell/pages, no server-side fetching; question payload typed in the backend models; chat holds only answers, one action bar holds article actions ("Screen states and controls"). Mockups for article details and chat buttons (approved): https://claude.ai/artifact/Q4bTycMwZPenBUjWGqQCAR.
- **Plan 3 (Next.js UI) is built and accepted** (built 2026-12-10; owner's manual acceptance passed 2026-12-11; merged to `main`): `frontend/` (Home, New Article states, Article View with details tab and per-step spend, Settings and monthly spend). Checks at merge: frontend 255 tests, typecheck and lint pass; backend 517 pass with `-m "not live"`. Dev run: `README.md`, `frontend/README.md`.
- Plan 2 also includes the revert endpoint ("Keep previous version", 2026-12-10). LangGraph is pinned with `==` (see `docs/upgrading-langgraph.md`).
- `docs/reference/prototype_graph.py`: the notebook's graph code (internal hosts scrubbed), the source Plan 1 ports from.
- Model roles (design §7.4): `query_gen`, `query_select`, `router`, `analyser` (nodes `analyser`, `write_check`), `writer` (`write`, `write_with_feedback`), `validator`. There is no "planner".

## How the prototype works

Main graph (`ResearcherState`, `context_schema=ConfigParams`, `MemorySaver`):
1. `start_research` → `start_query_search` fans out with `Send` to N `series_queries` (LLM produces queries split on `::`). On later cycles, each `additional_question` becomes a topic.
2. `query_select`: structured output `QuerySelection` picks ≤3 rewritten queries.
3. `tavily_searcher`: Tavily (news topic), filter by score cutoff, dedupe by title, load pages via the crawl farm (`ConsolidateDocs(...).load_docs(crawler=True)`), prefer farm text, fall back to Tavily raw. Helpers: `html_to_text` (trafilatura → bs4), `is_bad` (auth walls, `MIN_CHARS`), `clean_text`.
4. `writer_graph` subgraph (`WriterState`): `analyser` (structured `ArticlePlan`: a plan, or 1–3 questions) → `deep_researcher` → `additional_search` (reuses `tavily_searcher`) → back to `analyser`; or → `write_check` (`DocAnalysis`: write/research) → `write` (uses the plan, all docs, and 5 random StreamEye blog posts for tone).
5. `appraiser` (defined in cell 19, not reviewed closely yet).
6. `graph_validator` subgraph (`ValidatorState`): `validator` (returns `_PASS_` or feedback, checked against `ConfigParams.instructions`) ↔ `write_with_feedback`, up to `max_feedback_cycles`. Check how and whether it's wired into the main graph; cell 37 adds the node but shows no edge to it.

Models: `make_llm(thinking)` → `ChatOpenAI` against an OpenAI-compatible server (today a local RTX 4090; URL in `.env` only, network details in `CLAUDE.local.md`), model `Qwen3.8-27B-AWQ-INT4`. `llm` and `llm_base` differ only in `enable_thinking`. LangSmith tracing is on.

Human intervention today: done by hand through checkpoint-history helpers (`resume_subgraph_node`, `resume_from`), not through `interrupt()`.

## Phase 1 decisions (agreed 2026-12-07)

### Stages shown in the UI

The Progress Panel on the New Article screen shows the current stage. All human input goes through the chat panel. The chat history for an article is kept until the article is finished and is passed to the writer as extra context.

| # | UI stage | Graph nodes | Human step |
|---|---|---|---|
| 1 | Researching topic | `start_research` → `series_queries` → `query_select` → `tavily_searcher`; later rounds via `deep_researcher` → `additional_search` (show as "Researching, round N") | Only on recoverable failures (below) |
| 2 | Approve Plan | `interrupt()` after `analyser` returns a plan, before `write_check` | **HITL.** The plan is shown as Markdown in the Progress Panel. The human approves it, or sends feedback and the plan is regenerated. |
| 3 | Writing the Article | `write_check` → `write` | None |
| 4 | Feeding Back (Agent) | `validator` ↔ `write_with_feedback`, up to `max_feedback_cycles` | None (quiet loop) |
| 5 | Feedback by Agent | End of the validator loop | **Quiet.** No HITL, except when the validator overthinks and returns empty (see below). If `max_feedback_cycles` is reached, the article is marked **completed**. The last validator feedback and the article are shown in the Progress Panel, and the chat says the article is completed. |
| 6 | Finished Article | New Article screen (Progress Panel + chat) and Article View | The article is marked completed and shown in the Progress Panel as the finished article. The human can **still send feedback** in the chat. Typed feedback is applied in **one rewrite** (`write_with_feedback`: article + plan + sources + human feedback, no validator), then the article is completed again (changed 2026-12-14, `docs/plans/2026-12-14-human-edit-pass-design.md`). The finished question offers **Review with the agent** (`agent_review`): it runs `validator` ↔ `write_with_feedback` with `feedback_cycles` reset, so it gets the full `max_feedback_cycles`. In every rewrite the human's requests (feedback and chat notes) win over agent feedback, and among the human's own messages the latest wins; the validator does not see the human's messages (owner decision). The Article View has an "Edit article" button that opens the same chat and does the same thing for articles opened from the list. Implemented with a small `finished` node that holds the stage-6 interrupt (technical design §5.2); behaviour as described here. |

Completed is therefore not a terminal state: an article goes completed → in progress (editing) → completed for as many human passes as needed. The list counters ("in progress") should reflect this.

`graph_validator` is already wired: `appraiser` routes to it with `Command(goto="graph_validator")`.

### Recoverable failures → `interrupt()` with options

These are the `raise ValueError(...)` calls to replace. Each one shows a chat message with the options as buttons, and a router decides the next step from the human's reply.

| Where | Today | Options shown to the human |
|---|---|---|
| `series_queries` | "No feasible queries for the topic" | Change topic and retry / Retry / Cancel |
| `tavily_searcher` | "Not enough relevant articles" (nothing above `doc_relevance_cutoff`) | Change topic and retry / Retry / Lower the relevance cutoff and retry / Cancel |
| `tavily_searcher` | "All relevant results were walled or empty" | Change topic and retry / Retry / Cancel |
| `appraiser` | "Maximum cycles reached and no article" | Write with what we have / One more research round / Change topic / Cancel |
| `validator` | Validator returns empty content (overthinking, `finish_reason="length"`) | Retry without thinking / Override: the human types their own feedback, which goes to `write_with_feedback` / Finish the article as is. The last draft and any feedback so far are shown in the Progress Panel below the Plan. |

"Change topic" goes back to `start_research` with the new topic and resets `cycles`. "Cancel" ends the thread and marks the article as cancelled in the list.

### Invariant failures → keep as errors

These mean the code is wrong, not the topic. Keep raising. The UI marks the article "Failed at <stage>" and offers "Retry from last checkpoint" (resume the thread from its last Postgres checkpoint):

- `start_research`: "Missing topic", "Not first run, we should have additional questions"
- `series_queries` / `query_select`: "Queries or topic are empty", "No selected queries"
- `analyser`: "There is no plan supplied", "Research requested, but no additional questions", "There are no downloaded docs", "User topic is missing"
- `appraiser`: "No article and no additional queries"
- `deep_researcher`: "There are no additional questions to research"
- `validator` / `write_with_feedback`: "Both article and plan are required", "There should be feedback if this is routed here"

### Empty LLM output (the overthinking bug)

The thinking model can spend all of `max_tokens` (20000) thinking, stop with `finish_reason="length"`, and return `content == ""`. This is what makes `analyser` raise "No plan and no questions" and `appraiser` crash on an empty `final_article`.

- Handle it in **one place**: the LLM call wrapper used by every node. If content is empty or `finish_reason == "length"`, retry once with thinking off (or with a thinking budget), then surface the failure.
- In `analyser`, `write` and the research nodes, a surfaced failure is a recoverable failure: Retry / Retry without thinking / Cancel.
- In `validator`, it's the "Feedback by Agent" HITL in the table above.

### Known bug

`deep_researcher` does `response.content.split("::")`. `"".split("::")` returns `[""]`, so `if not queries` never fires and an empty query goes to Tavily. Fix: use structured output, like `QuerySelection` (already listed under Robustness below).

### UI notes from the wireframe

- Home: one shared list for everyone (no accounts), filter, sort (date / title), counters for total and in progress. Rows show title, date, author, word count, company.
- New Article: title, company (dropdown), author on the right; chat panel; Reply + Submit; Progress Panel in the centre (stage, then plan, then draft and feedback when relevant).
- Settings: thinking model, non-thinking (fast) model, article word target (default 2 000).
- "Start Research" in the left nav is Phase 2 (agent proposes topics from current industry news). It isn't in Phase 1.

## Assessment: a good base, needs a refactor not a rewrite

Keep: the graph shape, subgraphs, loops and limits, the prompts, the structured outputs, and the search/crawl layer.

Change for multi-user / office deployment:
- **Persistence:** `MemorySaver` → Postgres (or SQLite) checkpointer. One thread per article so runs survive restarts and can be resumed.
- **Human-in-the-loop:** use `interrupt()` at plan review, and probably also where the code now does `raise ValueError(...)` on dead ends ("no feasible queries", "not enough material", "research requested but no questions"), so a person can rephrase or approve more research instead of the run crashing.
- **Package structure:** move notebook globals (`llm`, `llm_base`, `today`, tone-sample loading inside `write`) into a package. Inject models per role (analyser, writer, validator, query generator) from settings or runtime context so each role can use local or cloud. The OpenAI-compatible local server makes this mostly config; consider `init_chat_model`.
- **Robustness:** switch free-text `::` parsing to structured output.
- **Concurrency:** nodes call `llm.invoke()` synchronously. Go async so several users' runs don't block each other.
- **Context / GPU memory:** `format_docs` puts full raw articles into analyser, writer and validator prompts. A 27B INT4 model on a 24 GB card has limited KV cache, shared between concurrent users. Plan for trimming or summarising sources, or routing the heavy steps to cloud models.
- **UX:** runs take minutes, so stream progress (current node) to the UI.

## Stack and deployment (decided 2026-12-07)

Details in `docs/plans/2026-12-07-technical-design.md`.

- **Next.js** (App Router, TS, standalone) UI + **FastAPI** running the LangGraph graph in-process (single uvicorn worker) + **Postgres** (checkpointer + app tables). SSE for live progress. One Next container per app, not a shared Node container.
- Rejected: Python-only UI (owner said no); LangGraph Agent Server (self-hosting needs a LangSmith license + Redis).
- **Develop and accept on the owner's Mac with OrbStack** first: day to day only Postgres runs in Docker, API and Next run natively; the container stack is tested on the server, not the Mac. Moving to the office Docker host comes after the owner is happy.
- **Production:** a Docker host whose own Caddy reaches api and web over the shared external `proxy` network. Host-specific details live in `CLAUDE.local.md`, never in this file. No auth in Phase 1.
- **Private intelligence by default:** the whole stack must run on any local OpenAI-compatible server (llama.cpp/llama-swap, vLLM, Ollama, LM Studio...). Don't hard-code or name one server in code or config. Cloud options: OpenAI (OpenAI-compatible adapter) and Claude through the `anthropic` SDK (Claude API or Bedrock). Provider adapters behind one LLM wrapper (design §7). Models are listed in `models.json`; adding one means a restart/rebuild, with no adding at runtime in Phase 1.
- Securing the network link to the local model server is out of scope for this project.

## Open questions (resume here)

1. ~~Plan review UX~~ Decided: approve, or feedback-and-regenerate. No direct plan editing in Phase 1.
2. ~~Other human checkpoints~~ Decided: see "Phase 1 decisions".
3. Phase 2 scope: only the topic-proposal idea so far.
4. ~~Users~~ Phase 1: no accounts, shared list; author is a free-text field on the article.
5. Which cloud models to enable, and which steps should default to local vs cloud? Both adapters (OpenAI-compatible, Anthropic) are in Plan 1; the example `models.json` ships cloud entries disabled.
6. ~~Deployment target~~ Decided: Mac + OrbStack first, then a Docker host behind a reverse proxy (specifics in `CLAUDE.local.md`).
7. ~~Output~~ Phase 1: Markdown only (view + `.md` download).
8. ~~Tone samples~~ Decided: one folder per company; Chromeye samples to be added by the owner.

## Working agreement

- This project follows the brainstorming → design doc → plan flow. Functionality, UI and the **technical design are approved**. Don't scaffold or install anything until the implementation plan is approved.
- When resuming, start from "Next steps" and the open questions above. Don't re-derive the assessment or re-open settled decisions unless the user asks.

## Next steps

1. ~~Choose the stack~~ Done. 2. ~~Write the technical design~~ Done and approved.
3. ~~Plan 1 review and build~~ Done 2026-12-08 (subagent-driven, review after each task, final whole-branch review). Merged to local `main`; push when the owner asks.
4. ~~CLI acceptance prep~~ Done 2026-12-09: Bedrock key (cost-tagged) checked with one call; local-model `length` failures fixed (token budgets, writer without thinking, see build notes); citations now `[n]` + `## Sources`; tests use the separate `blog_test` database (`TEST_DATABASE_URL`), and test threads were removed from `blog`. The owner is running the manual CLI acceptance with the new settings.
5. ~~Plan 2 (API + run manager + app tables)~~ Built 2026-12-09, merged to `main`.
5a. ~~Write Plan 3~~ Done and approved 2026-12-10. ~~Build Plan 3~~ Built 2026-12-10, accepted and merged to `main` 2026-12-11. Post-acceptance change merged to `main` 2026-12-12: Article View shows the approved plan and the last validator feedback (marked applied / not applied) as closed panels below the article (`docs/plans/2026-12-11-kept-plan-and-feedback.md`). Sub-plan 3c built and merged to `main` 2026-12-14: feedback on a finished article is one rewrite; agent review only on the **Review with the agent** button; human requests win in the rewrite prompt (`docs/plans/2026-12-14-plan-3c-human-edit-pass.md`). **Plan 4 started 2026-12-14:** API protection decided (see Plan 3 notes, "API protection"); monthly spend cap design drafted for review: `docs/plans/2026-12-14-spend-cap-design.md` (cap in `.env` only, refuses only paid-model calls, running articles finish, budget banner in the UI). Design approved 2026-12-14; **Plan 4a built and merged to `main` 2026-12-14** (squash; `docs/plans/2026-12-14-plan-4a-spend-cap.md`). Checks: backend 570 pass (`-m "not live"`), frontend 282 tests, typecheck and lint pass. **Plan 4 decisions (owner, 2026-12-14):** code reaches the host by `git clone`; all images are built on the host with `docker compose build` (no registry); existing articles move from the dev database to the production one by `pg_dump`/`pg_restore` (one database holds the checkpoints and the app tables); weekly backup of the database and the config outside git (`.env`, `models.json`, tone samples) to a configurable folder on the host (`BACKUP_DIR`), dated files, 8-week retention. **Plan 4b built, accepted by the owner and merged to `main` 2026-12-14** (`docs/plans/2026-12-14-plan-4b-deployment.md`; runbook `docs/deploy.md`): Docker images, compose services, local proxy profile (`deploy/local-test.sh`), backup/restore. Checks: backend 583 pass, frontend 282, typecheck and lint. Deployment reduced to two workflows 2026-12-14 (see Plan 4b notes). **Resume here:** the owner runs `deploy/bundle.sh` and Claude Code on the server follows `deploy/DEPLOY_AGENT.md`. Upgrading LangGraph follows `docs/upgrading-langgraph.md`.
6. **Remaining build order:** API → UI screens in DESIGN.md order (Home, New Article states, Article View, Settings) → local full-stack profile → office host migration.

## Build notes for Plan 2 (still valid; the CLI and graph rules)

- **Resuming a thread:** continue a failed or interrupted run with `Command(resume=hitl.NO_REPLY)`, never `None` (with `None`, LangGraph 1.2.25 replays the old reply into the next question). The one exception is the revert's time-travel call: graph input `None` **with** a `checkpoint_id` (`runs/revert.py`); a `Command(resume=...)` is never sent with a `checkpoint_id`. Ask the human only when a question is pending and no task has an error (check subgraph tasks too, `aget_state(subgraphs=True)`). See `cli.drive`.
- **Graph wiring rule:** a node that can ask a question routes with `Command` on every path and has no fixed out-edge (LangGraph runs both). `writer_graph` is a wrapper node for the same reason. The validator subgraph must not use `Command.PARENT`.
- **Change topic** resets the current thread (owner decision 2026-12-08, may revisit before office production: alternative is a new thread per topic). Every new state field must be checked against the `change_topic` reset list in `graph/nodes/research.py`. `kept_validator_feedback` (2026-12-11) is cleared only there: it holds the last real validator feedback after a pass, "Finish as is" and an edit-pass start, and lives in graph state so a revert restores it (row column `kept_feedback_md`). `edit_only` (2026-12-14) marks a one-rewrite human pass: `write_with_feedback` ends the validator subgraph instead of going to `validator`; it survives a failed rewrite so Retry still ends after the rewrite.
- **Cancel** wins at every gate, including `finished`; the UI should hide or relabel it at stage 6 so a completed article isn't marked cancelled. For an article with `completed_at` set, the run manager turns a gate Cancel into a put-back to the finished version (see Plan 3 notes).
- **Done in Plan 2:** the API checks the company against the tone folders, validates reply payloads, uses a connection pool, reads paused-subgraph values via `aget_state(subgraphs=True)`, persists the model choice per article, and compose binds Postgres to `127.0.0.1`.
- **Bedrock auth:** `AWS_BEARER_TOKEN_BEDROCK` (long-term key for the office host), else the AWS credential chain (`AWS_PROFILE` / CLI login on the Mac). No Anthropic API key. Empty values in `.env` count as unset.
- **Local model server:** `LOCAL_LLM_URL` must end in `/v1` (not `/api/v1`).
- **Token budgets (2026-12-09):** `max_tokens_fast` 10 000, `max_tokens_thinking` 30 000. A 2 000-word article with citations is ~4 500 tokens, and local Qwen spends ~20 000 tokens thinking on writer/validator prompts. The writer role runs on the thinking model **with thinking off**; analyser and validator still think. So for `write` / `write_with_feedback` the "Retry without thinking" option equals "Retry": the UI can hide it there. Prompt + budget must stay under the server's context (`--max-model-len`); the analyser prompt grows with each research round.
- **Citations:** articles cite with inline `[n]` markers and end with a `## Sources` numbered list (`1. [Title](url)`), set in `INSTRUCTIONS` (`graph/context.py`).

## Build notes for Plan 3

Full endpoint list and `curl` examples: `docs/api.md`. The Next.js client is generated from the OpenAPI schema (`/openapi.json`).

- **SSE** (`GET /api/articles/{id}/events`): `snapshot` (`{article, messages}`) comes first and again after every reconnect; `article` carries the full row; `chat` one message; `progress` `{text}` one line; `deleted` ends the stream; `: ping` comment every 15 s. The bus drops the oldest event when a subscriber falls 256 behind, so on reconnect, trust the new snapshot.
- **List summary** has `pending_kind` (the `kind` of the pending question). Kinds: `plan_approval`, `no_queries`, `no_relevant_results`, `all_walled`, `max_cycles`, `empty_output`, `validator_empty`, `finished`. A `needs_input` article has a pending question (`pending_interrupt`: `kind`, `stage`, `message`, `options`, `details`); a `completed` article has the `finished` question with one option, `agent_review` (typed text is always feedback, never routed, and starts a one-rewrite edit pass). Option ids: `approve` (plan approval; free text is plan feedback), `change_topic` (needs text), `retry`, `retry_no_thinking`, `lower_cutoff`, `write_anyway`, `one_more_round`, `override` (needs text), `finish`, `agent_review` (finished article: run the agent review), `cancel`.
- **Keep previous version:** for an article with `completed_at` set that is `editing`, `failed` or `needs_input`, show **Keep previous version** (`POST .../revert`) instead of Cancel; Delete stays. After it the article is `completed` with the `finished` question again. For a `failed` row with `completed_at` set, show Keep previous version as the primary action (Retry may resume the abandoned pass, which needs the model and applies the old feedback); the UI can't tell an interrupted revert from an interrupted edit pass. Replying Cancel on a finished article is refused (422); a Cancel that arrives through free text puts the article back to its finished version (or, if that fails, ends it `failed` with a hint to use Keep previous version).
- **Cancel:** hide it once `completed_at` is set (the cancel endpoint answers 409). A reply of `{"option": "cancel"}` is a 422 where Cancel isn't offered (plan approval, finished, validator-empty), so the UI uses `POST .../cancel` there.
- **Retry without thinking:** hide it for `write` and `write_with_feedback` (writer runs with thinking off, so it equals Retry).
- **Lost reply:** when a run fails before it resumes the graph (for example a model was removed from `models.json`), the user's reply is lost and Retry asks the same question again. The UI should say so.
- **422 shape:** every 422 (field validation, model check, unknown company, bad reply) has `detail` as a list of `{loc, msg, type}`; 404 and 409 have a string `detail`.
- **Protect the backend from the UI (owner note 2026-12-10):** while the graph is in motion (`status` `running`/`editing`, i.e. no pending question), disable the chat input, Reply/Submit, and every button that calls the API for that article (retry, revert, delete, option buttons), so a user can't fire a second call at a running article. Leave only what is safe: Cancel (before `completed_at`), Keep previous version (after it), and reading. The server already answers 409 for a conflicting call; the UI should not rely on that.
- **Duplicate chat messages:** a message published while the snapshot is read can arrive twice (in the snapshot and as a `chat` event). Dedupe chat messages by `id`.
- **Models and spend:** models are fixed per article at creation. Show spend from `cost_usd` and the token counts on the article and `cost_usd` in the list; month totals come from `GET /api/usage?month=YYYY-MM`.
- **API protection (decided 2026-12-14):** a `Host`/`Origin` check is not a boundary. Two generic layers: (1) the host's Caddy block answers only allowed client addresses (`remote_ip`) and the api publishes no port; (2) the **monthly spend cap** in the backend (`MONTHLY_SPEND_CAP_USD`, Plan 4a), which limits the damage from any caller. Keep this file generic: the real proxy setup and network rules for a given deployment go in `CLAUDE.local.md`.
- **Deploy:** the api service has no published port; only the host's Caddy routes `/api/*` to it over the `proxy` network. No auth or token in Phase 1 (owner decision 2026-12-09: LAN only, no extra protection). `APP_ENV` defaults to `dev` (CORS for `localhost`/`127.0.0.1` on any port); `prod` turns CORS off. Single uvicorn worker. The api's start command must contain `--workers 1 --timeout-graceful-shutdown 3` (without the timeout an open SSE stream keeps uvicorn waiting and the shutdown hook never runs). It lives in `backend/Dockerfile`'s `CMD`; a compose `command:` would replace it, so don't add one without both flags. `--reload` in dev ends a running article as "Interrupted by a server restart" (Retry).
- **Tests:** live tests need `RUN_LIVE=1` (they spend real credit). Never run bare `pytest -m pg`; use `-m "pg and not live"`.

## Build notes for Plan 4a (monthly spend cap)

- `MONTHLY_SPEND_CAP_USD` (`.env` only; empty = no cap, `0` = paid models always refused). `runs/budget.py` reads the month's `llm_calls.cost_usd` (UTC month, Tavily not counted). Paid = a model with `local: false`.
- At the cap, for a paid article: create, reply (any option but `cancel`) and retry answer **409** with a string `detail` ("Monthly budget reached ($x of $y). Articles using only local models still work."). The check runs before anything is written (no chat line, question unchanged). Runs already accepted finish. Exempt: option `cancel` and `finish` (neither calls a model). Typed text that the router would read as Cancel is still checked: use the Cancel button. A run that waited in the queue is re-checked when it gets its slot and fails with the budget message (the queue is unbounded; without this a burst accepted below the cap would all run).
- `GET /api/budget` → `{month, spent_usd, cap_usd, state}`; `state` `none` / `ok` / `warning` (80%) / `reached`.
- UI: `BudgetBanner` in the shell; read-only Monthly budget card in Settings; `useBudgetBlocked(ids)` locks Start, the chat options and reply box, and Retry for paid articles at the cap. List rows have no model ids, so Retry there relies on the 409.

## Build notes for Plan 4b (deployment)

**Two workflows only (owner, 2026-12-14). Don't add options, profiles or a bundled proxy.** `docs/deploy.md` is one short page.
1. **Dev on the Mac:** `deploy/compose.sh up -d db` + native `uvicorn --reload` + `pnpm dev`. No containers for api/web on the Mac and no Caddy there.
2. **Deploy on the server:** `deploy/bundle.sh` on the Mac packs `.env` (with the server's `LOCAL_LLM_URL` and `BACKUP_DIR=/opt/blog-writer-2026-backups`), `models.json`, `blog_samples/` and a `db.dump`, plus `deploy/DEPLOY_AGENT.md`. Claude Code on the server follows that file: install/update in `/opt/blog-writer-2026`, restore the dump on first install only, test through the `proxy` network, cron backup, then hand the owner the Caddy block. Deployment testing happens on the server, not the Mac.

- Compose: db, api, web. api and web join the external `proxy` network as `blog-agent-api:8000` / `blog-agent-web:3000` and publish no ports. The owner's own Caddy (another stack) routes `/api/*` → api with `flush_interval -1` (SSE), rest → web; the block, with a `remote_ip private_ranges` allow-list, is in `DEPLOY_AGENT.md` step 9.
- Always run compose through `deploy/compose.sh` (it passes the repo-root `.env`, which fills `${POSTGRES_PASSWORD}` in the api's `DATABASE_URL`).
- Never run a native API and a container api against one database: each run manager's `recover()` on start fails rows the other is running.
- Backups: `deploy/backup.sh` (tests in `backend/tests/deploy/`, with a stub `COMPOSE`), newest 8 kept; `tar` with `COPYFILE_DISABLE=1`. `deploy/restore.sh [--yes] <dump>` brings `db` up first.
- Bedrock models name their key in `models.json` like the others: `"api_key_env": "AWS_BEARER_TOKEN_BEDROCK"` (passed to the SDK as `api_key`). Without `api_key_env` the SDK's default chain is used (`AWS_PROFILE` on a dev machine).

## Build notes for Plan 4 (from the Plan 3 build)

- **pnpm 11** (`packageManager` in `frontend/package.json`); `frontend/pnpm-workspace.yaml` holds `allowBuilds` (sharp, unrs-resolver off). The web Dockerfile must use pnpm 11 and the lockfile.
- **`.gitignore`:** `/articles/` is anchored to the repo root (it is the CLI's output folder); the unanchored rule had been swallowing `frontend/src/app/articles`.
- **Question payload is typed in the backend models.** An old dev row with a malformed `pending_interrupt` would now answer 500 on GET; delete such rows.
- **API client:** regenerate with `pnpm gen:api` after any API change (`docs/api.md`). `NEXT_PUBLIC_API_BASE` is `http://localhost:8000` in dev and empty in prod (same-origin `/api`), so the web image build needs it empty.
- **`useArticleInFlight` lock** holds until both the article and the list queries have refetched after a call, so buttons stay disabled a little longer than the request.
- **Cancel and Keep previous version are also locked while a request is in flight** (owner to confirm; the build notes above allowed them during a run).
- **Article View tiles:** Time = "start to latest completion" (`created_at` to `completed_at`); Length = words plus the **current** target. No first-completion time or per-article word target is stored; both would need a migration if the owner wants them.
- **New endpoint** `GET /api/articles/{id}/usage` (spend per step and model), used by the details tab.
