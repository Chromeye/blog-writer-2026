# Plan 2 · API and run manager Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the Plan 1 graph inside a FastAPI process as background tasks, one per article, with app tables in Postgres, a live event stream per article, and endpoints for everything the Phase 1 UI does. It also records the tokens every model call spends and what they cost. By the end, a whole article can be driven with `curl`.

**Architecture:** One uvicorn worker holds a psycopg `AsyncConnectionPool`. The `AsyncPostgresSaver` checkpointer and a small SQL repository (`db/repo.py`) share that pool. A `RunManager` owns one `asyncio.Task` per running article. It streams the graph, copies what the UI needs from each graph step into the `articles` row, writes chat messages, and publishes events on an in-memory bus. The SSE endpoint relays the bus to the browser. HTTP handlers never run the graph themselves; they validate input, call the manager and return.

**Tech Stack:** Python 3.12, FastAPI, uvicorn, psycopg 3 (+ pool), `langgraph-checkpoint-postgres`, pydantic v2. Tests use pytest, pytest-asyncio and httpx (`ASGITransport`), with Postgres 17 (the `blog_test` database).

**Spec:** `docs/plans/2026-12-07-technical-design.md` §8 (persistence), §9 (run manager and streaming), §10 (API), §12a (local dev), §13 (testing). Product rules: `CLAUDE.md` "Phase 1 decisions" and "Build notes for Plan 2". Plan 1 (`docs/plans/2026-12-07-plan-1-graph-package.md`) for the graph interfaces.

### Plan series
1. ~~Graph package + CLI~~ (built 2026-12-08).
2. **This plan:** API, app tables, run manager, SSE, restart recovery.
3. Next.js UI (DESIGN.md screens), generated from this plan's OpenAPI.
4. Deployment (local full-stack profile with Caddy; office host). Hint: the api service's compose `command` must contain `--workers 1 --timeout-graceful-shutdown 3` (an open SSE stream otherwise blocks uvicorn's shutdown, so `manager.shutdown()` never runs).

### Changes from the technical design (items 1 and 2 confirmed by the owner 2026-12-09; the rest to confirm in review)

1. **No SQLAlchemy or Alembic.** We use plain psycopg with numbered `.sql` migration files and a version table. There are three small tables, and design §14.8 already wants one psycopg pool shared with the checkpointer. Plain SQL on that pool gets there with fewer parts.
2. **Models are fixed per article.** The thinking and fast model are copied from Settings onto the article when it is created, and every later step of that article uses them. Everything else (word target, limits) still comes from Settings each time the article starts, resumes or retries (design §8). A Settings change can't switch models halfway through an article, and the CLI build note "persist the model choice per article" is covered. To try an article with another model, cancel or delete it and create a new one with that model selected in Settings (owner, 2026-12-09).
3. **Retry is `Command(resume=NO_REPLY)`**, not `astream(None)` (design §9). This follows the Plan 1 build note: `None` replays the last reply into the next question.
4. **Fewer SSE event types.** The stream sends `snapshot` (the whole article + chat, first and after each reconnect), `article` (the full article row after every change), `chat` (one new message) and `progress` (one progress line). Stage, plan, draft, feedback, interrupt, status and error all live in the article row, so one `article` event carries them. The full row is a few KB, which is fine for this load.
5. **Companies come from the tone-sample folders** (sub-folders of `TONE_SAMPLES_DIR` except `default`), served by `GET /api/companies`. They are not a Settings field. The company list and the path-traversal guard then share one source.
6. **Create takes `topic`** (the form's single text field, design §8 "Title vs topic"), not `title`.
7. **Health checks the database only.** Reaching the model servers is not checked in Phase 1.
7a. **Cancel at a pending question** marks the row cancelled without resuming the graph with `cancel` (design §9). That is fine because cancelled is terminal: the thread is never resumed.

### Added by the owner (2026-12-09)

8. **Delete an article.** `DELETE /api/articles/{id}` stops its run if one is going, then removes the article, its chat and its LangGraph thread. Its spend records stay (as "deleted article"), so monthly totals stay true.
9. **Token spend and cost.** Every model attempt (retries and failed runs too) records role, model, input and output tokens and its cost in an `llm_calls` table.
   - Prices live in `models.json` as two fields per model: `price_in_per_mtok` and `price_out_per_mtok` (USD per million tokens). They are required when `local` is false and optional for local models, which cost 0.
   - The article and the list carry token and cost totals. `GET /api/usage?month=YYYY-MM` gives the month's totals per model, for the cost-tagged Bedrock key's monthly check.
10. **Revert endpoint added** (owner decision 2026-12-10): `POST /api/articles/{id}/revert` ("Keep previous version") puts an article back at its last finished version. Design: `docs/plans/2026-12-09-keep-previous-version-design.md`.

## Global Constraints

- Run all commands from `backend/` with `uv run`. The package is `blog_agent`; new code goes under `backend/src/blog_agent/{db,runs,api}`, tests under `backend/tests/{db,runs,api}`.
- **Single uvicorn worker** (`--workers 1`). The run registry and the event bus are in-process.
- No IPs, hostnames, keys or office names in code, defaults, docs or commit messages. Never print a database URL or a key, including in error messages and test output.
- Tests that need Postgres are marked `@pytest.mark.pg` and use `TEST_DATABASE_URL` (a database named `*_test`; `conftest.py` refuses anything else). Tests never read `DATABASE_URL`. Tests never touch the network; models, search and fetcher are the Plan 1 fakes (`tests/fakes.py`).
- Resume a thread with `Command(resume=reply)`, or `Command(resume=NO_REPLY)` to continue after a failure. Never resume with `None`.
- Ask the human only when a question is pending and no task has an error (`has_failed_task`, Task 1). Read state with `aget_state(cfg, subgraphs=True)`.
- Status values (design §8): `queued`, `researching`, `needs_input`, `writing`, `validating`, `completed`, `editing`, `failed`, `cancelled`. "In progress" = every status except `completed`, `failed`, `cancelled`.
- Stage names (UI): `STAGES` in `runs/stages.py`, verbatim. A failure message reads `Failed at <stage name>: <error>`.
- Max concurrent runs: `MAX_CONCURRENT_RUNS` env var, default **2** (design §14.7). Runs over the limit wait with status `queued`.
- A run interrupted by a server stop or restart ends `failed`, with `error = "Interrupted by a server restart"` (design §8), never `cancelled`.
- `Cancel` is refused (409) for an article that has ever completed (`completed_at` set) (CLAUDE.md build note: a completed article must not end up cancelled).
- Dev CORS: allow origin `http://localhost:3000` only when `APP_ENV=dev` (design §11).
- Postgres in `deploy/docker-compose.yml` binds to `127.0.0.1` only.
- Spend: every adapter call's tokens are recorded, including the no-thinking retry, attempts whose output is unusable, and calls in runs that later fail or are cancelled. Cost = `input_tokens × price_in_per_mtok / 1e6 + output_tokens × price_out_per_mtok / 1e6`, computed when the call is recorded (a later price change doesn't rewrite history). Local models without prices cost 0.
- Deleting an article never deletes its `llm_calls` rows (`ON DELETE SET NULL`).

## Review Focus

1. **Server stop mid-run.** Stopping or reloading uvicorn while an article is researching cancels its task. The article must end `failed` with "Interrupted by a server restart", not `cancelled`, and Retry must carry on from the checkpoint. Test: Task 7 `test_shutdown_marks_running_articles_failed_not_cancelled`.
2. **Retry of an article that never ran.** An article still `queued` when the server stopped has no checkpoint. Retry must start its run from the topic, not resume an empty thread. Test: Task 7 `test_retry_without_checkpoint_starts_the_run`.
3. **Double click on a chat button.** Two replies arrive at once. Exactly one resumes the graph; the other gets 409 and adds no chat message. Test: Task 7 `test_two_replies_at_once_resume_once`.
4. **A model removed from `models.json`** after an article started. The next reply or retry must end `failed` with a message naming the model, not a 500 or a stuck spinner. Test: Task 7 `test_reply_with_removed_model_fails_cleanly`.
5. **Bad reply payloads.** An option not on offer, `cancel` sent to a finished article, or an option that needs text sent without text: 422, no chat message, graph not resumed. Test: Task 9 `test_reply_rejects_bad_payloads`.

---

### Task 1: Shared run helpers, company list, safe company names

The CLI has private helpers the run manager needs too. Move them to `runs/stages.py` and make them public, so both use the same code. Also give the tone library a company list and refuse unsafe names.

**Files:**
- Modify: `backend/src/blog_agent/runs/stages.py`, `backend/src/blog_agent/cli.py` (import the moved helpers, delete the private copies)
- Modify: `backend/src/blog_agent/tone.py`, `backend/src/blog_agent/config.py`
- Test: `backend/tests/runs/test_stages.py`, `backend/tests/test_tone.py`, `backend/tests/test_config.py`, `backend/tests/test_cli.py` (must still pass unchanged apart from imports)

**Interfaces:**
- Produces (`runs/stages.py`):
  - `EVENT_STAGE: dict[str, int]` (was `cli._EVENT_STAGE`)
  - `def snapshot_stage(snapshot: StateSnapshot) -> int | None` (was `_snapshot_stage`)
  - `def has_failed_task(snapshot: StateSnapshot) -> bool` (was `_has_failed_task`)
  - `def progress_text(event: dict) -> str` (was `cli._event_line`, without the two leading spaces; the CLI adds them)
  - `def merged_values(snapshot: StateSnapshot) -> dict`: the snapshot's values, overlaid with the values of any paused subgraph task (recursively, innermost wins). This gives the plan while the writer subgraph is paused at plan approval.
- Produces (`tone.py`): `ToneLibrary.companies() -> list[str]`, the sorted sub-folder names of `root` except `default` and names starting with `.`; `ToneLibrary.sample` uses the `default` folder for any company name not matching `^[a-z0-9][a-z0-9_-]*$` (after `.lower()`).
- Produces (`config.py`): `EnvSettings.max_concurrent_runs: int = 2`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/runs/test_stages.py
def test_progress_text_lines():
    assert progress_text({"kind": "sources_found", "count": 1, "tavily_fallbacks": 0}) == \
        "Found 1 source (0 from search-result text)."
    assert progress_text({"kind": "research_round", "round": 2}) == "Researching, round 2."
    assert progress_text({"kind": "validator_cycle", "cycle": 1, "of": 3}) == "Reviewer pass 1 of up to 3."

async def test_merged_values_reads_paused_subgraph():
    # Build the graph with InMemorySaver and the happy-path script from tests/graph/test_build.py,
    # run to the plan_approval interrupt, then:
    snap = await g.aget_state(c, subgraphs=True)
    assert "article_plan" not in snap.values or not snap.values["article_plan"]
    assert merged_values(snap)["article_plan"] == "PLAN"
    assert merged_values(snap)["user_topic"] == TOPIC

# tests/test_tone.py
def test_companies_lists_folders_except_default(tmp_path):
    for name in ("streameye", "chromeye", "default", ".git"):
        (tmp_path / name).mkdir()
    (tmp_path / "notes.md").write_text("x")
    assert ToneLibrary(tmp_path).companies() == ["chromeye", "streameye"]

def test_sample_refuses_path_names(tmp_path):
    root = tmp_path / "lib"
    (root / "default").mkdir(parents=True); (root / "default" / "a.md").write_text("# A\nbody")
    (tmp_path / "secret").mkdir(); (tmp_path / "secret" / "s.md").write_text("# S\nleak")
    lib = ToneLibrary(root)
    assert [s.title for s in lib.sample("../secret", k=1)] == ["A"]
    assert [s.title for s in lib.sample("default/../../secret", k=1)] == ["A"]

# tests/test_config.py
def test_max_concurrent_runs_default(monkeypatch):  # reuse the existing env fixture pattern
    assert load_settings().max_concurrent_runs == 2
```

Move the existing CLI tests of the moved helpers (if any test calls `cli._snapshot_stage` / `_has_failed_task` / `_event_line`) to `tests/runs/test_stages.py` under the new names.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/runs/test_stages.py tests/test_tone.py tests/test_config.py -q`
Expected: FAIL (ImportError on `progress_text`, `merged_values`; no `companies`).

- [ ] **Step 3: Move the helpers and add the new code**

`merged_values`: start from `dict(snapshot.values)`; for each task whose `state` is a `StateSnapshot`, update with `merged_values(task.state)`.

- [ ] **Step 4: Run the whole suite**

Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check .`
Expected: all pass (CLI tests unchanged in behaviour).

- [ ] **Step 5: Commit**

```bash
git add backend/src/blog_agent/runs/stages.py backend/src/blog_agent/cli.py backend/src/blog_agent/tone.py backend/src/blog_agent/config.py backend/tests
git commit -m "refactor(runs): share stage helpers; tone company list and safe names"
```

---

### Task 2: Token usage and model prices

**Files:**
- Modify: `backend/src/blog_agent/llm/types.py`, `llm/registry.py`, `llm/invoke.py`, `llm/providers/openai_compatible.py`, `llm/providers/anthropic.py`
- Modify: `backend/src/blog_agent/runs/stages.py`, `backend/src/blog_agent/cli.py`
- Modify: `backend/tests/fakes.py` (`ep()` and `ep_claude()` get `price_in_per_mtok=1.0, price_out_per_mtok=2.0` by default, so existing tests stay valid)
- Modify: `deploy/models.example.json`, `docs/models-json.md`; and the git-ignored `deploy/models.json` (owner confirms the prices)
- Test: `backend/tests/llm/test_registry.py`, `test_invoke.py`, `test_openai_compatible.py`, `test_anthropic.py`, `backend/tests/runs/test_stages.py`

**Interfaces:**
- Produces (`llm/types.py`):
  - `@dataclass(frozen=True) class Usage: input_tokens: int; output_tokens: int`
  - `LLMResult.usage: Usage | None = None`. The default keeps every existing `LLMResult(...)` call valid.
- Produces (`llm/registry.py`):
  - `ModelEntry.price_in_per_mtok: float | None = Field(None, ge=0)` and `price_out_per_mtok: float | None = Field(None, ge=0)`, in USD per million tokens. When `local` is false both are required, else `ValueError("price_in_per_mtok and price_out_per_mtok are required for a cloud model (local=false)")`.
  - `def call_cost(entry: ModelEntry, usage: Usage) -> float`: 0.0 when the entry has no prices (local), else the Global Constraints formula.
- Adapters set `usage`:
  - `openai_compatible`: from `AIMessage.usage_metadata` (`input_tokens`, `output_tokens`), on both paths (`msg`, and `out["raw"]` for structured output). On `LengthFinishReasonError` / `ContentFilterFinishReasonError`, from `e.completion.usage` (`prompt_tokens`, `completion_tokens`). `None` when the server sends no usage.
  - `anthropic`: `Usage(msg.usage.input_tokens + (msg.usage.cache_creation_input_tokens or 0) + (msg.usage.cache_read_input_tokens or 0), msg.usage.output_tokens)`. We don't use prompt caching, so cache tokens are priced as input.
- `LLMClient.call`: right after **each** `adapter.generate(...)` (before the refusal and bad-output checks) with `result.usage` set: `report("llm_usage", role=role, model=entry.id, input_tokens=..., output_tokens=...)`.
- `progress_text(event) -> str | None`: `None` for `llm_usage` (not a progress line). The CLI prints nothing for `None`.
- `deploy/models.example.json`: the three cloud entries get both price fields, filled from each provider's public pricing page at build time (Claude on Bedrock: the Bedrock on-demand price for that region). `docs/models-json.md`: both fields in the field table, the cloud-only rule, and the cost formula.

- [ ] **Step 1: Write the failing tests**

```python
# tests/llm/test_registry.py
def test_cloud_model_needs_prices():
    with pytest.raises(ValidationError, match="required for a cloud model"):
        ep("c", local=False, price_in_per_mtok=None, price_out_per_mtok=None)

def test_local_model_needs_no_prices():
    assert ep("l", local=True, price_in_per_mtok=None, price_out_per_mtok=None).price_in_per_mtok is None

def test_call_cost():
    assert call_cost(ep("c", price_in_per_mtok=3, price_out_per_mtok=15),
                     Usage(1_000_000, 200_000)) == pytest.approx(6.0)
    assert call_cost(ep("l", local=True, price_in_per_mtok=None, price_out_per_mtok=None),
                     Usage(5000, 500)) == 0.0

# tests/llm/test_invoke.py
async def test_usage_reported_for_each_attempt(monkeypatch):
    events = []
    monkeypatch.setattr("blog_agent.llm.invoke.report", lambda kind, **d: events.append((kind, d)))
    # adapter scripted: LLMResult("", None, "length", Usage(900, 30000)), then
    # LLMResult("ok", None, "complete", Usage(900, 400))
    await client.call("writer", MSGS)
    usage = [d for k, d in events if k == "llm_usage"]
    assert [(u["input_tokens"], u["output_tokens"]) for u in usage] == [(900, 30000), (900, 400)]
    assert usage[0]["role"] == "writer" and usage[0]["model"] == "<the writer's model id>"

# tests/llm/test_openai_compatible.py (respx, as the existing tests)
async def test_usage_from_response(): ...       # usage {"prompt_tokens": 120, "completion_tokens": 30} → Usage(120, 30), plain and structured
async def test_usage_on_length_error(): ...     # structured call, finish_reason "length" → usage still set

# tests/llm/test_anthropic.py (fake stream, as the existing tests)
async def test_usage_includes_cache_tokens(): ...  # input 100, cache_creation 20, cache_read 5, output 40 → Usage(125, 40)

# tests/runs/test_stages.py
def test_usage_events_are_not_progress_lines():
    assert progress_text({"kind": "llm_usage", "input_tokens": 1}) is None
```

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/llm tests/runs/test_stages.py -q`
Expected: FAIL (ImportError on `Usage`, `call_cost`).

- [ ] **Step 3: Implement prices, `Usage`, adapter usage, reporting; update the example file and the field guide**

- [ ] **Step 4: Run the whole suite**

Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check .`
Expected: all pass. Then `uv run blog-agent --help` exits 0. A real `models.json` with an enabled cloud model without prices must fail at startup with the message above.

- [ ] **Step 5: Commit**

```bash
git add backend deploy/models.example.json docs/models-json.md
git commit -m "feat(llm): report token usage per call; model prices for cloud models"
```

---

### Task 3: Connection pool, migrations and the repository

**Files:**
- Modify: `backend/src/blog_agent/persistence.py`
- Create: `backend/src/blog_agent/db/__init__.py`, `db/migrate.py`, `db/migrations/0001_init.sql`, `db/models.py`, `db/repo.py`
- Modify: `backend/tests/conftest.py` (add the `pool` fixture)
- Test: `backend/tests/db/test_migrate.py`, `backend/tests/db/test_repo.py` (all `@pytest.mark.pg`)

**Interfaces:**
- Produces (`persistence.py`): `@asynccontextmanager async def open_pool(database_url: str, max_size: int = 10) -> AsyncIterator[AsyncConnectionPool]`. Connection kwargs: `autocommit=True`, `prepare_threshold=0`, `row_factory=dict_row` (what `AsyncPostgresSaver` needs). Pool opened with `open=False` + `await pool.open()`. `open_checkpointer` stays for the CLI.
- Produces (`db/migrate.py`): `async def migrate(pool: AsyncConnectionPool) -> int`. Applies `migrations/NNNN_*.sql` files in name order whose number is above `app_schema_version.version`, each in one transaction with the version bump, and returns the current version. Run it under `pg_advisory_xact_lock` so two processes can't migrate at once.
- Produces (`db/models.py`, pydantic v2):
  - `Status = Literal["queued","researching","needs_input","writing","validating","completed","editing","failed","cancelled"]`; `IN_PROGRESS: frozenset[Status]` (every status except completed, failed, cancelled)
  - `class Article(BaseModel)`: one field per `articles` column below, plus read-only totals from `llm_calls`: `input_tokens: int`, `output_tokens: int`, `cost_usd: float`
  - `class ArticleSummary(BaseModel)`: `id, title, company, author, status, stage, failed_stage, pending_kind: str | None, word_count, cost_usd, created_at, updated_at, completed_at`
  - `class ModelUsage(BaseModel)`: `model_id: str, calls: int, input_tokens: int, output_tokens: int, cost_usd: float`
  - `class ChatMessage(BaseModel)`: `id: int, article_id: UUID, role: Literal["agent","user","system"], author: str | None, text: str, options: list[dict] | None, chosen_option: str | None, created_at: datetime`
  - `class Counters(BaseModel)`: `total: int, in_progress: int`
  - `Sort = Literal["date_desc","date_asc","title_asc","title_desc"]`
- Produces (`db/repo.py`) `class Repo` (`__init__(self, pool)`):
  - `create_article(topic: str, company: str, author: str, choice: ModelChoice) -> Article`: status `queued`, stage 1, title = topic
  - `get_article(id: UUID) -> Article | None`
  - `update_article(id: UUID, **fields) -> Article`: only `articles` column names, not the totals (else `ValueError`), built with `psycopg.sql.Identifier`; `jsonb` columns wrapped in `Jsonb`; always sets `updated_at = now()`
  - `list_articles(q: str | None, sort: Sort) -> list[ArticleSummary]`: `q` matches title, author or company, case-insensitive substring (`ILIKE` with `%`, `_`, `\` escaped)
  - `counters() -> Counters` over all articles
  - `add_message(article_id, role, text, *, author=None, options=None, chosen_option=None) -> ChatMessage`; `messages(article_id) -> list[ChatMessage]` in id order
  - `load_settings_data() -> dict | None`; `save_settings_data(data: dict) -> None` (upsert row id 1); `delete_settings_data() -> None`
  - `fail_interrupted() -> int`: every article in `queued, researching, writing, validating, editing` → `status='failed'`, `failed_stage=stage`, `error='Interrupted by a server restart'`, `pending_interrupt=NULL`; returns the count
  - `ping() -> None` (`SELECT 1`)
  - `add_llm_call(article_id: UUID, role: str, model_id: str, input_tokens: int, output_tokens: int, cost_usd: float) -> None`
  - `delete_article(id: UUID) -> bool`: False when there was no such article
  - `usage_for_month(year: int, month: int) -> list[ModelUsage]`: `llm_calls` in that calendar month (UTC), deleted articles included, ordered by `cost_usd` desc
  - `get_article`, `update_article` and `list_articles` fill the totals with one aggregate over `llm_calls` (a `LEFT JOIN LATERAL` or a grouped subquery), `0` when there are no calls

`0001_init.sql`:

```sql
CREATE TABLE articles (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  title text NOT NULL, topic text NOT NULL, company text NOT NULL,
  author text NOT NULL DEFAULT '',
  status text NOT NULL CHECK (status IN ('queued','researching','needs_input','writing',
         'validating','completed','editing','failed','cancelled')),
  stage smallint NOT NULL DEFAULT 1, research_round smallint NOT NULL DEFAULT 1,
  pending_interrupt jsonb, failed_stage smallint, error text,
  progress_note text NOT NULL DEFAULT '',
  plan_md text NOT NULL DEFAULT '', article_md text NOT NULL DEFAULT '',
  last_feedback_md text NOT NULL DEFAULT '', word_count integer NOT NULL DEFAULT 0,
  sources jsonb NOT NULL DEFAULT '[]', edit_round smallint NOT NULL DEFAULT 0,
  thinking_model text NOT NULL, fast_model text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz
);
CREATE INDEX articles_created_at ON articles (created_at DESC);
CREATE TABLE chat_messages (
  id bigserial PRIMARY KEY,
  article_id uuid NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
  role text NOT NULL CHECK (role IN ('agent','user','system')),
  author text, text text NOT NULL, options jsonb, chosen_option text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX chat_messages_article ON chat_messages (article_id, id);
CREATE TABLE settings (
  id smallint PRIMARY KEY CHECK (id = 1), data jsonb NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE llm_calls (
  id bigserial PRIMARY KEY,
  article_id uuid REFERENCES articles(id) ON DELETE SET NULL,
  role text NOT NULL, model_id text NOT NULL,
  input_tokens integer NOT NULL, output_tokens integer NOT NULL,
  cost_usd numeric(12,6) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX llm_calls_article ON llm_calls (article_id);
CREATE INDEX llm_calls_created_at ON llm_calls (created_at);
```

(`app_schema_version (version integer NOT NULL)` is created by `migrate()` itself, not by a migration.) The LangGraph thread id of an article is `str(article.id)`.

- [ ] **Step 1: Add the `pool` fixture to `tests/conftest.py`**

An async fixture that opens `open_pool(os.environ["TEST_DATABASE_URL"])`, runs `migrate`, runs `TRUNCATE articles, chat_messages, settings, llm_calls RESTART IDENTITY CASCADE`, and yields the pool. Tests that use it are `pg`-marked, so the existing skip and `_test` guard apply.

- [ ] **Step 2: Write the failing tests**

```python
# tests/db/test_migrate.py  (pytestmark = pytest.mark.pg)
async def test_migrate_is_idempotent(pool):
    assert await migrate(pool) == 1
    assert await migrate(pool) == 1

# tests/db/test_repo.py  (pytestmark = pytest.mark.pg)
CHOICE = ModelChoice("think-a", "fast-a")

async def test_create_and_get(pool):
    repo = Repo(pool)
    a = await repo.create_article("AI video", "streameye", "Nick", CHOICE)
    assert (a.status, a.stage, a.title, a.thinking_model) == ("queued", 1, "AI video", "think-a")
    assert await repo.get_article(a.id) == a

async def test_update_rejects_unknown_columns(pool):
    a = await Repo(pool).create_article("t", "c", "", CHOICE)
    with pytest.raises(ValueError):
        await Repo(pool).update_article(a.id, **{"status; drop table articles": "x"})

async def test_update_jsonb_and_updated_at(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    q = {"kind": "plan_approval", "stage": 2, "message": "m", "options": [], "details": {}}
    b = await repo.update_article(a.id, status="needs_input", pending_interrupt=q,
                                  sources=[{"title": "T", "url": "u", "score": 0.9}])
    assert b.pending_interrupt == q and b.sources[0]["url"] == "u"
    assert b.updated_at > a.updated_at

async def test_list_filter_sort_and_counters(pool):
    repo = Repo(pool)
    for topic, status in [("Beta", "completed"), ("alpha", "researching"), ("Gamma", "failed")]:
        a = await repo.create_article(topic, "streameye", "Ann", CHOICE)
        await repo.update_article(a.id, status=status)
    assert [s.title for s in await repo.list_articles(None, "title_asc")] == ["alpha", "Beta", "Gamma"]
    assert [s.title for s in await repo.list_articles("ALP", "date_desc")] == ["alpha"]
    assert [s.title for s in await repo.list_articles("100%", "date_desc")] == []
    assert await repo.counters() == Counters(total=3, in_progress=1)

async def test_summary_pending_kind(pool): ...
    # status needs_input with pending_interrupt kind plan_approval → summary.pending_kind == "plan_approval"

async def test_messages_in_order(pool): ...
    # add agent (with options), user (chosen_option "approve"), system; messages() returns them in that order

async def test_settings_round_trip(pool):
    repo = Repo(pool)
    assert await repo.load_settings_data() is None
    await repo.save_settings_data({"word_target": 1500})
    await repo.save_settings_data({"word_target": 1800})
    assert await repo.load_settings_data() == {"word_target": 1800}
    await repo.delete_settings_data()
    assert await repo.load_settings_data() is None

async def test_usage_totals_on_article_and_summary(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    assert (a.input_tokens, a.cost_usd) == (0, 0.0)
    await repo.add_llm_call(a.id, "writer", "think-a", 1000, 200, 0.012)
    await repo.add_llm_call(a.id, "router", "fast-a", 50, 5, 0.0)
    a = await repo.get_article(a.id)
    assert (a.input_tokens, a.output_tokens, a.cost_usd) == (1050, 205, pytest.approx(0.012))
    assert (await repo.list_articles(None, "date_desc"))[0].cost_usd == pytest.approx(0.012)

async def test_delete_keeps_spend(pool):
    repo = Repo(pool)
    a = await repo.create_article("t", "c", "", CHOICE)
    await repo.add_message(a.id, "agent", "hi")
    await repo.add_llm_call(a.id, "writer", "think-a", 1000, 200, 0.012)
    assert await repo.delete_article(a.id) is True
    assert await repo.get_article(a.id) is None and await repo.messages(a.id) == []
    assert await repo.delete_article(a.id) is False
    now = datetime.now(UTC)
    [u] = await repo.usage_for_month(now.year, now.month)
    assert (u.model_id, u.calls, u.cost_usd) == ("think-a", 1, pytest.approx(0.012))

async def test_usage_for_month_excludes_other_months(pool): ...
    # insert a call, then UPDATE llm_calls SET created_at = created_at - interval '40 days';
    # usage_for_month(this month) == []

async def test_fail_interrupted(pool):
    # one article per status; after fail_interrupted() == 5, the five live statuses are failed
    # with error "Interrupted by a server restart" and failed_stage == their stage;
    # needs_input, completed, failed, cancelled rows are unchanged
```

- [ ] **Step 3: Run them to see them fail**

Run: `uv run pytest tests/db -q`
Expected: FAIL (ImportError).

- [ ] **Step 4: Implement `open_pool`, `migrate`, models and `Repo`**

- [ ] **Step 5: Run the tests**

Run: `uv run pytest tests/db -q`
Expected: PASS (not skipped: `.env` has `TEST_DATABASE_URL`).

- [ ] **Step 6: Commit**

```bash
git add backend/src/blog_agent/persistence.py backend/src/blog_agent/db backend/tests/conftest.py backend/tests/db
git commit -m "feat(db): shared pool, SQL migrations, articles/chat/settings/llm_calls repository"
```

---

### Task 4: App settings and article fields from graph state

Pure functions with no database. They decide what goes into the `articles` row.

**Files:**
- Create: `backend/src/blog_agent/runs/settings.py`, `backend/src/blog_agent/runs/sync.py`
- Test: `backend/tests/runs/test_settings.py`, `backend/tests/runs/test_sync.py`

**Interfaces:**
- Produces (`runs/settings.py`):
  - `class AppSettings(BaseModel)` (`extra="forbid"`): `thinking_model: str`, `fast_model: str`, `word_target: int = Field(2000, ge=300, le=6000)`, `doc_relevance_cutoff: float = Field(0.5, ge=0.1, le=0.95)`, `max_cycles: int = Field(3, ge=1, le=6)`, `max_feedback_cycles: int = Field(2, ge=0, le=5)`, `max_results: int = Field(2, ge=1, le=10)`, `max_doc_chars: int = Field(12000, ge=2000, le=50000)`. Numeric defaults must equal `RunParams()` (test pins it).
  - `def default_settings(models: dict[str, ModelEntry]) -> AppSettings` (models from `default_choice`)
  - `def check_models(s: AppSettings, models: dict[str, ModelEntry]) -> None`: raises `ValueError("thinking_model <id> is not an enabled thinking model")` (and the same for fast) when the id is missing or the slot isn't in its `use_for`
  - `def settings_from_data(data: dict | None, models) -> AppSettings`: `None` or invalid stored data → defaults; a stored model id that is no longer enabled → that slot's default
  - `def run_params(s: AppSettings) -> RunParams`: `dataclasses.replace(RunParams(), ...)` with the six numeric fields
- Produces (`runs/sync.py`):
  - `def word_count(md: str) -> int`: words in the article before a line `## Sources`, after removing citation markers `[n]` (`re.findall(r"[^\W_][\w'’-]*", body)`)
  - `def article_title(md: str) -> str | None`: text of the first `# ` heading line, stripped, else None
  - `def status_for_stage(stage: int, *, editing: bool) -> Status | None`: 1 → `researching`; 3 → `writing`; 4, 5 → `validating`; with `editing=True`, stages 3–5 → `editing`; 2 and 6 → None (they're only reached at an interrupt)
  - `def fields_from_update(update: dict) -> dict`: one node's update dict → article columns. `article_plan` → `plan_md`; `final_article` → `article_md` + `word_count` (+ `title` when it has an H1); `last_validator_feedback` → `last_feedback_md`; `research_round` → `research_round`; `user_topic` → `topic` + `title` (change topic: the title follows the new topic until an article exists, so a later `final_article` H1 overrides it). Other keys are ignored. Non-dict updates (e.g. `None`) give `{}`.
  - `def fields_from_values(values: dict) -> dict`: same mapping as above over full state, plus `sources` = `[{"title", "url", "score"}]` from `result_docs` in order.

- [ ] **Step 1: Write the failing tests**

```python
# tests/runs/test_settings.py
def test_numeric_defaults_match_run_params():
    s, p = AppSettings(thinking_model="a", fast_model="b"), RunParams()
    assert (s.word_target, s.doc_relevance_cutoff, s.max_cycles, s.max_feedback_cycles,
            s.max_results, s.max_doc_chars) == (p.word_target, p.doc_relevance_cutoff,
            p.max_cycles, p.max_feedback_cycles, p.max_results, p.max_doc_chars)

def test_run_params_carries_settings():
    p = run_params(AppSettings(thinking_model="a", fast_model="b", word_target=1500, max_cycles=2))
    assert (p.word_target, p.max_cycles, p.instructions) == (1500, 2, RunParams().instructions)

def test_check_models_rejects_unknown_and_wrong_slot():
    models = {"t": ep("t", use_for=["thinking"]), "f": ep("f", use_for=["fast"])}
    check_models(AppSettings(thinking_model="t", fast_model="f"), models)
    with pytest.raises(ValueError, match="thinking_model f"):
        check_models(AppSettings(thinking_model="f", fast_model="f"), models)
    with pytest.raises(ValueError, match="fast_model gone"):
        check_models(AppSettings(thinking_model="t", fast_model="gone"), models)

def test_settings_from_data_falls_back():
    models = {"t": ep("t", local=True)}
    assert settings_from_data(None, models) == default_settings(models)
    assert settings_from_data({"word_target": "lots"}, models) == default_settings(models)
    s = settings_from_data({"thinking_model": "gone", "fast_model": "t", "word_target": 1500}, models)
    assert (s.thinking_model, s.word_target) == ("t", 1500)

# tests/runs/test_sync.py
ARTICLE = "# Big Title\n\nOne two three [1].\n\n## Sources\n\n1. [A](https://a.example)\n"

def test_word_count_stops_at_sources():
    assert word_count(ARTICLE) == 5   # Big Title One two three
    assert word_count("") == 0

def test_article_title():
    assert article_title(ARTICLE) == "Big Title"
    assert article_title("no heading") is None

def test_status_for_stage():
    assert [status_for_stage(s, editing=False) for s in range(1, 7)] == \
        ["researching", None, "writing", "validating", "validating", None]
    assert status_for_stage(4, editing=True) == "editing"
    assert status_for_stage(1, editing=True) == "researching"

def test_fields_from_update():
    assert fields_from_update({"final_article": ARTICLE, "force_write": False}) == \
        {"article_md": ARTICLE, "word_count": 5, "title": "Big Title"}
    assert fields_from_update({"user_topic": "New", "result_docs": None}) == {"topic": "New", "title": "New"}
    assert fields_from_update(None) == {}

def test_fields_from_values_sources():
    docs = [{"title": "T", "url": "https://a.example", "score": 0.9, "content": "", "raw": "x",
             "published_date": None, "raw_source": "farm", "farm_status": "ok"}]
    f = fields_from_values({"user_topic": "t", "article_plan": "P", "result_docs": docs})
    assert f["plan_md"] == "P"
    assert f["sources"] == [{"title": "T", "url": "https://a.example", "score": 0.9}]
```

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/runs/test_settings.py tests/runs/test_sync.py -q`
Expected: FAIL (ImportError).

- [ ] **Step 3: Implement `runs/settings.py` and `runs/sync.py`**

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/runs -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/src/blog_agent/runs/settings.py backend/src/blog_agent/runs/sync.py backend/tests/runs
git commit -m "feat(runs): app settings and article fields from graph state"
```

---

### Task 5: Event bus

**Files:**
- Create: `backend/src/blog_agent/runs/events.py`
- Test: `backend/tests/runs/test_events.py`

**Interfaces:**
- Produces: `class EventBus`:
  - `publish(article_id: UUID, kind: Literal["article","chat","progress","deleted"], data: dict) -> None` (sync, never blocks)
  - `@asynccontextmanager subscribe(article_id: UUID) -> AsyncIterator[asyncio.Queue[tuple[str, dict]]]`: a queue per subscriber with `maxsize=256`; on a full queue the oldest event is dropped to make room; leaving the context removes the subscriber
  - `subscriber_count(article_id: UUID) -> int` (for tests and health)

- [ ] **Step 1: Write the failing tests**

```python
async def test_publish_reaches_only_that_articles_subscribers():
    bus, a, b = EventBus(), uuid4(), uuid4()
    async with bus.subscribe(a) as qa, bus.subscribe(b) as qb:
        bus.publish(a, "progress", {"text": "x"})
        assert qa.get_nowait() == ("progress", {"text": "x"})
        assert qb.empty()

async def test_unsubscribe_on_exit():
    bus, a = EventBus(), uuid4()
    async with bus.subscribe(a):
        assert bus.subscriber_count(a) == 1
    assert bus.subscriber_count(a) == 0
    bus.publish(a, "progress", {})  # no subscribers: no error

async def test_full_queue_drops_oldest():
    bus, a = EventBus(), uuid4()
    async with bus.subscribe(a) as q:
        for i in range(300):
            bus.publish(a, "progress", {"i": i})
        assert q.qsize() == 256
        assert q.get_nowait()[1] == {"i": 44}
```

- [ ] **Step 2: Run to see them fail** — `uv run pytest tests/runs/test_events.py -q` → FAIL (ImportError).
- [ ] **Step 3: Implement `EventBus`**
- [ ] **Step 4: Run** — `uv run pytest tests/runs/test_events.py -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(runs): in-process event bus per article"`

---

### Task 6: Run manager: start, stream, interrupts, failures, cancel

**Files:**
- Create: `backend/src/blog_agent/runs/manager.py`
- Create: `backend/tests/runs/conftest.py` (fixtures below)
- Test: `backend/tests/runs/test_manager.py` (`@pytest.mark.pg`)

**Interfaces:**
- Consumes: `Repo`, `Article` (Task 3); `AppSettings`, `settings_from_data`, `run_params` (Task 4); `fields_from_update`, `fields_from_values`, `status_for_stage` (Task 4); `EventBus` (Task 5); `EVENT_STAGE`, `stage_for_node`, `stage_for_question`, `snapshot_stage`, `has_failed_task`, `merged_values`, `progress_text`, `STAGES` (Task 1); `HumanReply`, `NO_REPLY`, `RunCancelled` (`graph/hitl.py`); `ModelChoice`, `RegistryError`; `Usage`, `call_cost` (Task 2).
- Produces (`runs/manager.py`):
  - `ContextFactory = Callable[[RunParams, ModelChoice], RunContext]`
  - `class Conflict(Exception)`: the request doesn't fit the article's state (the API turns it into 409)
  - `class RunManager`:
    - `__init__(self, graph: CompiledStateGraph, repo: Repo, bus: EventBus, context_for: ContextFactory, models: dict[str, ModelEntry], max_concurrent: int)`
    - `async def start(self, article_id: UUID) -> None`: schedules the run with input `{"user_topic": a.topic, "company": a.company}`
    - `async def cancel(self, article_id: UUID) -> Article`
    - `async def delete(self, article_id: UUID) -> None`: `KeyError` when there's no such article
    - `def is_running(self, article_id: UUID) -> bool`
    - `async def wait(self, article_id: UUID) -> None`: awaits the article's task if any (tests and shutdown)
    - `async def shutdown(self) -> None`
    - (Task 7 adds `reply` and `retry`)
  - Every article change goes through one private helper that does `repo.update_article(...)` then `bus.publish(id, "article", article.model_dump(mode="json"))`. Every chat message goes through one helper that does `repo.add_message(...)` then publishes `"chat"`.

**How a run goes** (`_run(article_id, graph_input)`, the body of each task):

1. Status `queued` until a slot is free (`asyncio.Semaphore(max_concurrent)`).
2. Build the context: `settings_from_data(await repo.load_settings_data(), models)` → `run_params`; models from the article's `thinking_model`/`fast_model`. A `RegistryError` (model no longer enabled) is a failure (step 6) with `error = str(exc)`.
3. `graph.astream(graph_input, cfg, context=ctx, stream_mode=["updates","custom"], subgraphs=True)` with `cfg = {"configurable": {"thread_id": str(article_id)}}`.
   - `custom` chunk of kind `llm_usage`: `repo.add_llm_call(article_id, role, model, input_tokens, output_tokens, call_cost(models[model], Usage(...)))` (cost 0.0 if the model is no longer in `models`), then publish `"article"` with the refreshed row. It is not a progress line.
   - Other `custom` chunk: `progress_note = progress_text(chunk)`, `stage = EVENT_STAGE.get(kind)` if any, status from `status_for_stage(stage, editing=article.edit_round > 0)`; publish `"progress"` `{"text": ...}` as well.
   - `updates` chunk: for each `node, update` (skip `__interrupt__`): stage from `stage_for_node(node)`; status as above; plus `fields_from_update(update)`. Write only when something changed.
4. Stream ended: `snap = await graph.aget_state(cfg, subgraphs=True)`; write `fields_from_values(merged_values(snap))`.
   - Interrupt pending (`snap.interrupts`) and no failed task: `q = snap.interrupts[0].value`; `pending_interrupt = q`, `stage = q["stage"]`, `progress_note = ""`; agent chat message `text=q["message"], options=q["options"]`. If `q["kind"] == "finished"`: `status = "completed"`, `completed_at = now()`; else `status = "needs_input"`.
   - No interrupt: a failure (step 6) with error `"The run ended without a result"`.
5. `RunCancelled` (the human picked Cancel at a gate) → `status = "cancelled"`, `pending_interrupt = None`, system message `"Cancelled."`.
6. Any other exception → `status = "failed"`, `failed_stage = snapshot_stage(...) or current stage`, `error = str(exc) or type(exc).__name__`, `pending_interrupt = None`, system message `f"Failed at {STAGES[stage-1]}: {error}"`. Log the traceback (`logging.exception`); never log the database URL.
7. `asyncio.CancelledError`: if the article is in `self._deleting` → no database writes, re-raise; if it is in `self._cancelling` → handle as 5; otherwise (shutdown) → status `failed`, error `"Interrupted by a server restart"`, then re-raise.

`cancel(article_id)`: `Conflict` if the status is `cancelled` or `completed_at` is set (the article has completed at least once); if a task is running or queued → add to `_cancelling`, `task.cancel()`, `await` it; otherwise (`needs_input`, `failed`) → set `cancelled` directly, clear `pending_interrupt`, system message `"Cancelled."`. Returns the updated article.

`delete(article_id)`: before its first `await`, reserve the article in `self._busy: set[UUID]` (`Conflict` if already reserved; Task 7's `reply`, `retry` and `cancel` use the same set); if a task runs or waits for a slot → add to `_deleting`, `task.cancel()`, await it. Then `await graph.checkpointer.adelete_thread(str(article_id))`, `repo.delete_article(article_id)`, publish `"deleted"` `{}`. Allowed in every status.

`shutdown()`: cancel every task (not via `_cancelling`) and await them all.

**Test fixtures** (`tests/runs/conftest.py`):
- `graph`: `build_graph(AsyncPostgresSaver(pool))` after `setup()`.
- `make_manager(llm_script, *, search=None, max_concurrent=2, models=None)`: returns `(manager, repo, bus)`.
  - It builds **one** `FakeLLM(llm_script)` and one search fake (default `FakeSearch([[good_hit()]])`) per manager. `context_for(params, choice)` returns `make_ctx(params=params, llm=<that FakeLLM>, search=<that search>)`. A fresh FakeLLM per call would replay the script from the start on every resume.
  - Like `build_context`, `context_for` raises `RegistryError(f"unknown model: {id}")` when `choice` names a model not in `models`.
  - `models` defaults to `{"think-a": ep("think-a", use_for=["thinking"]), "fast-a": ep("fast-a", use_for=["fast"])}`.
- `BlockingSearch`: a search fake whose `search` waits on an `asyncio.Event` before returning hits.
- `UsageLLM(FakeLLM)` in `tests/fakes.py`: like `FakeLLM`, and each call first does `report("llm_usage", role=role, model="think-a", input_tokens=100, output_tokens=10)`.
- Move `article`, `good_hit`, `gen`, `sel`, `plan`, `asks`, `WRITE_VERDICT`, `script` and `FlakySearch` from `tests/graph/test_build.py` into `tests/fakes.py` so both test packages import them.

- [ ] **Step 1: Write the failing tests**

```python
pytestmark = pytest.mark.pg

async def new_article(repo):
    return await repo.create_article("AI video", "streameye", "Nick", ModelChoice("think-a", "fast-a"))

async def test_start_runs_to_plan_approval(make_manager):
    m, repo, bus = make_manager(script())
    a = await new_article(repo)
    async with bus.subscribe(a.id) as q:
        await m.start(a.id); await m.wait(a.id)
        kinds = [q.get_nowait()[0] for _ in range(q.qsize())]
    a = await repo.get_article(a.id)
    assert (a.status, a.stage) == ("needs_input", 2)
    assert a.pending_interrupt["kind"] == "plan_approval"
    assert a.plan_md == "PLAN" and a.sources[0]["url"] == "https://a.example/1"
    msgs = await repo.messages(a.id)
    assert msgs[-1].role == "agent" and msgs[-1].options[0]["id"] == "approve"
    assert "progress" in kinds and kinds[-1] == "chat"

async def test_statuses_seen_while_running(make_manager):
    # subscribe, start, wait; the "article" events' statuses in order start with
    # "queued" or "researching" and include "researching" before "needs_input"

async def test_invariant_failure_marks_failed(make_manager):
    m, repo, _ = make_manager(script(query_select=[ValueError("boom")]))
    a = await new_article(repo)
    await m.start(a.id); await m.wait(a.id)
    a = await repo.get_article(a.id)
    assert (a.status, a.failed_stage, a.error) == ("failed", 1, "boom")
    assert (await repo.messages(a.id))[-1].text == "Failed at Researching topic: boom"

async def test_cancel_while_waiting_for_input(make_manager): ...
    # start → needs_input; cancel → status cancelled, pending_interrupt None, last message "Cancelled."

async def test_cancel_while_running(make_manager):
    # context_for's search blocks on an asyncio.Event; start, wait until status researching,
    # cancel → status cancelled; m.is_running(a.id) is False

async def test_cancel_refused_once_completed(make_manager):
    # repo.update_article(a.id, status="completed", completed_at=now) → cancel raises Conflict

async def test_concurrency_limit_queues(make_manager):
    # max_concurrent=1, blocking search; start two articles; the second stays "queued"
    # until the first's search is released

async def test_usage_recorded_per_call(make_manager):
    # make_manager with UsageLLM(script()) (add an `llm=` override to the fixture);
    # start → plan approval; n = len(llm.calls)
    # a.input_tokens == 100 * n, a.output_tokens == 10 * n,
    # a.cost_usd == pytest.approx(n * (100 * 1.0 + 10 * 2.0) / 1e6)   # ep() default prices
    # no message or progress_note mentions llm_usage

async def test_delete_waiting_article_removes_thread(make_manager):
    # start → needs_input; subscribe; delete → repo.get_article is None,
    # graph.aget_state(cfg) has empty values, the last bus event is ("deleted", {})

async def test_delete_running_article(make_manager):
    # BlockingSearch; start; wait until researching; delete → no task left, article gone,
    # no "cancelled"/"failed" write happened after the delete (row stays absent)

async def test_unknown_model_fails_cleanly(make_manager):
    m, repo, _ = make_manager(script(), models={"think-a": ep("think-a")})  # fast-a missing
    a = await new_article(repo)
    await m.start(a.id); await m.wait(a.id)
    a = await repo.get_article(a.id)
    assert a.status == "failed" and "fast-a" in a.error
```

- [ ] **Step 2: Run to see them fail** — `uv run pytest tests/runs/test_manager.py -q` → FAIL (ImportError).
- [ ] **Step 3: Implement `RunManager` (start, `_run`, usage recording, cancel, delete, wait, shutdown)**
- [ ] **Step 4: Run** — `uv run pytest tests/runs tests/graph -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(runs): run manager streams the graph into the articles table"`

---

### Task 7: Run manager: reply, retry, edit passes, restart recovery

**Files:**
- Modify: `backend/src/blog_agent/runs/manager.py`
- Test: `backend/tests/runs/test_manager.py` (`@pytest.mark.pg`)

**Interfaces:**
- Produces:
  - `class BadReply(ValueError)`: the payload doesn't fit the pending question (the API turns it into 422)
  - `async def reply(self, article_id: UUID, reply: HumanReply) -> Article`
  - `async def retry(self, article_id: UUID) -> Article`
  - `async def recover(self) -> int`: calls `repo.fail_interrupted()` (startup only)

**`reply`**. Before its first `await`, reserve the article in `self._busy: set[UUID]` (`Conflict` if it's already there, or if a task runs for it); release the reservation if a check below fails. Two concurrent replies therefore can't both pass. `retry` and `cancel` use the same reservation; `delete` (Task 6) reserves too but doesn't need the run to be idle.
- `Conflict` unless the article is `needs_input` or `completed` with a `pending_interrupt`, and no task runs for it.
- `BadReply` when: `option` is set and not an id in `pending_interrupt["options"]`; or the picked option has `needs_text` and `text` is empty; or both `option` and `text` are empty; or `text` is over 10 000 characters.
- User chat message: `text` = the typed text, else the option's label; `author`, `chosen_option = option`.
- Clear `pending_interrupt`. If the article was `completed`: `edit_round += 1`, `status = "editing"`, `stage = 4`. Else `status` from the question's stage (`researching` for stage 1 and 2 questions, `validating` for 4–5).
- Schedule `_run(article_id, Command(resume=reply))` (the reply dict as given, with `author`).

**`retry`**:
- `Conflict` unless `status == "failed"`.
- Clear `error`, `failed_stage`; status `queued`.
- If the thread has no checkpoint (`aget_state` values and next both empty): schedule the first input, as in `start`. Else schedule `Command(resume=NO_REPLY)`.

- [ ] **Step 1: Write the failing tests**

```python
async def test_approve_then_finished(make_manager):
    m, repo, _ = make_manager(script())
    a = await new_article(repo); await m.start(a.id); await m.wait(a.id)
    await m.reply(a.id, {"option": "approve", "author": "Nick"}); await m.wait(a.id)
    a = await repo.get_article(a.id)
    assert (a.status, a.stage, a.article_md) == ("completed", 6, "ARTICLE")
    assert a.completed_at is not None and a.pending_interrupt["kind"] == "finished"
    user = [x for x in await repo.messages(a.id) if x.role == "user"]
    assert (user[0].text, user[0].author, user[0].chosen_option) == ("Approve plan", "Nick", "approve")

async def test_feedback_on_completed_article_is_an_edit_pass(make_manager):
    m, repo, _ = make_manager(script(writer=[ok("ARTICLE"), ok("ARTICLE 2")],
                                     validator=[ok("_PASS_"), ok("_PASS_")]))
    # start, approve, wait → completed; reply {"text": "shorter intro"} → status "editing",
    # edit_round 1; wait → completed again, article_md "ARTICLE 2", edit_round 1

async def test_two_replies_at_once_resume_once(make_manager):
    # at plan approval: results = await asyncio.gather(m.reply(id, approve), m.reply(id, approve),
    # return_exceptions=True) → exactly one Conflict; exactly one user message

async def test_reply_conflicts_when_nothing_pending(make_manager): ...
    # running article (blocked search) → Conflict; failed article → Conflict

async def test_reply_validation(make_manager):
    # at plan approval: {"option": "nope"} → BadReply; {} → BadReply; {"text": "x" * 10001} → BadReply
    # at no_queries (script query_gen returning no queries): {"option": "change_topic"} without text → BadReply
    # at finished: {"option": "cancel"} → BadReply (finished offers no options)
    # after each, messages() unchanged and pending_interrupt unchanged

async def test_retry_from_checkpoint_does_not_repeat_work(make_manager):
    # FlakySearch (fails once, as in tests/graph/test_build.py) → failed; retry → needs_input
    # plan_approval; query_gen called 3 times in total, query_select once

async def test_retry_without_checkpoint_starts_the_run(make_manager):
    # create an article, never start it; repo.update_article(status="failed");
    # retry → runs → needs_input plan_approval

async def test_retry_conflicts_unless_failed(make_manager): ...

async def test_reply_with_removed_model_fails_cleanly(make_manager):
    # run to plan approval with models {think-a, fast-a}; rebuild the manager with
    # models={"fast-a": ...} on the same pool/graph; reply approve → failed, "think-a" in error

async def test_shutdown_marks_running_articles_failed_not_cancelled(make_manager):
    # blocking search; start; wait until researching; await m.shutdown()
    # → status "failed", error "Interrupted by a server restart"; then a new manager with an
    # unblocked search: retry → needs_input plan_approval

async def test_recover_fails_live_rows(make_manager):
    # rows in researching and needs_input; recover() == 1; needs_input row untouched
```

- [ ] **Step 2: Run to see them fail** — `uv run pytest tests/runs/test_manager.py -q` → FAIL (AttributeError: no `reply`).
- [ ] **Step 3: Implement `reply`, `retry`, `recover`**
- [ ] **Step 4: Run** — `uv run pytest tests/runs -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(runs): replies, retry from checkpoint, edit passes, restart recovery"`

---

### Task 8: FastAPI app, lifespan, settings, models, companies, health

**Files:**
- Modify: `backend/pyproject.toml` (`uv add fastapi "uvicorn[standard]"`; `uv add --dev httpx`)
- Create: `backend/src/blog_agent/api/__init__.py`, `api/app.py`, `api/deps.py`, `api/settings.py`, `api/meta.py`
- Create: `backend/tests/api/conftest.py`
- Test: `backend/tests/api/test_settings_api.py`, `backend/tests/api/test_meta_api.py` (`@pytest.mark.pg`)

**Interfaces:**
- Produces (`api/deps.py`):
  - `@dataclass class AppDeps: models: dict[str, ModelEntry]; tone: ToneLibrary; repo: Repo; bus: EventBus; manager: RunManager`
  - `def get_deps(request: Request) -> AppDeps` (reads `request.app.state.deps`)
  - `@asynccontextmanager async def open_app_deps() -> AsyncIterator[AppDeps]`: production wiring. `load_env_file()`, `load_settings()`, `load_models(env.models_file)` (fail at startup if invalid), `open_pool(env.database_url)`, `migrate`, `AsyncPostgresSaver(pool)` + `setup()`, `build_graph(saver)`, `RunManager(..., context_for=lambda p, c: build_context(env, p, c), max_concurrent=env.max_concurrent_runs)`, `await manager.recover()`; on exit `await manager.shutdown()`.
- Produces (`api/app.py`): `def create_app(open_deps: Callable[[], AbstractAsyncContextManager[AppDeps]] = open_app_deps) -> FastAPI` (lifespan enters `open_deps()` and stores it on `app.state.deps`; all routers under `/api`; CORS middleware for `http://localhost:3000` only when `APP_ENV` is `dev`, read via `os.environ.get("APP_ENV", "dev")`; `create_app` does not load `.env`, `open_app_deps` does); `app` is lazy: a module `__getattr__("app")` loads `.env` and calls `create_app()` on first access, so importing the module has no side effects and `uvicorn blog_agent.api.app:app` works.
- Endpoints:
  - `GET /api/settings` → `AppSettings` (`settings_from_data`)
  - `PUT /api/settings` body `AppSettings` → 422 on pydantic errors or `check_models` `ValueError` (message in `detail`); saved and returned
  - `POST /api/settings/reset` → deletes the row; returns `default_settings`
  - `GET /api/models` → `[{"id", "label", "local", "use_for"}]` for every enabled model, in file order
  - `GET /api/companies` → `deps.tone.companies()`
  - `GET /api/usage?month=YYYY-MM` (default: the current UTC month; a bad value → 422) → `{"month": "2026-12", "total_cost_usd": float, "models": [{"model_id", "label", "calls", "input_tokens", "output_tokens", "cost_usd"}]}`. `label` comes from `models`, or is the id when the model is no longer listed.
  - `GET /api/health` → `{"status": "ok"}` 200 when `repo.ping()` works, else 503 `{"status": "db_unreachable"}` (exception type only, no URL)
- Test fixtures (`tests/api/conftest.py`):
  - `tone_dir`: a tmp dir with `streameye/` and `chromeye/`, one sample each.
  - `make_deps(llm_script=None, models=None) -> AppDeps`: built on the test `pool` with `make_manager` (Task 6).
  - `make_client(...)`: an async context manager yielding `(client, deps)`. It runs `create_app(lambda: _yield(deps))`, enters `app.router.lifespan_context(app)`, and the client is `httpx.AsyncClient(transport=ASGITransport(app), base_url="http://test")`.

- [ ] **Step 1: Write the failing tests**

```python
pytestmark = pytest.mark.pg

async def test_settings_defaults_save_reset(make_client):
    async with make_client() as (c, deps):
        s = (await c.get("/api/settings")).json()
        assert (s["word_target"], s["thinking_model"]) == (2000, "think-a")
        r = await c.put("/api/settings", json={**s, "word_target": 1500})
        assert r.status_code == 200 and (await c.get("/api/settings")).json()["word_target"] == 1500
        assert (await c.post("/api/settings/reset")).json()["word_target"] == 2000

async def test_settings_rejects_bad_values(make_client):
    async with make_client() as (c, deps):
        s = (await c.get("/api/settings")).json()
        assert (await c.put("/api/settings", json={**s, "word_target": 10})).status_code == 422
        assert (await c.put("/api/settings", json={**s, "thinking_model": "gone"})).status_code == 422
        assert (await c.put("/api/settings", json={**s, "extra": 1})).status_code == 422

async def test_usage_endpoint(make_client):
    async with make_client() as (c, deps):
        a = await deps.repo.create_article("t", "streameye", "", ModelChoice("think-a", "fast-a"))
        await deps.repo.add_llm_call(a.id, "writer", "think-a", 1000, 200, 0.0014)
        await deps.repo.add_llm_call(None, "writer", "gone-model", 10, 1, 0.5)
        u = (await c.get("/api/usage")).json()
        assert u["total_cost_usd"] == pytest.approx(0.5014)
        assert [m["label"] for m in u["models"]] == ["gone-model", "think-a"]
        assert (await c.get("/api/usage?month=2026-13")).status_code == 422
        assert (await c.get("/api/usage?month=2020-01")).json()["models"] == []

async def test_models_companies_health(make_client):
    async with make_client() as (c, deps):
        assert [m["id"] for m in (await c.get("/api/models")).json()] == ["think-a", "fast-a"]
        assert (await c.get("/api/companies")).json() == ["chromeye", "streameye"]
        assert (await c.get("/api/health")).json() == {"status": "ok"}

def test_cors_only_in_dev(monkeypatch):
    # APP_ENV=prod: create_app() has no CORSMiddleware; APP_ENV=dev: it allows exactly
    # ["http://localhost:3000"]  (inspect app.user_middleware; no lifespan needed)
```

- [ ] **Step 2: Run to see them fail** — `uv run pytest tests/api -q` → FAIL (ImportError).
- [ ] **Step 3: Implement deps, app factory and the routers**
- [ ] **Step 4: Run** — `uv run pytest tests/api -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(api): app factory, settings, models, companies, usage, health"`

---

### Task 9: Article endpoints

**Files:**
- Create: `backend/src/blog_agent/api/articles.py`
- Test: `backend/tests/api/test_articles_api.py` (`@pytest.mark.pg`)

**Interfaces:**
- Consumes: `AppDeps` (Task 8); `RunManager.start/reply/retry/cancel`, `Conflict`, `BadReply` (Tasks 6–7); `Repo` (Task 3); `settings_from_data` (Task 4).
- Request models: `class NewArticle(BaseModel)`: `topic: str` (stripped, 1–500 chars), `company: str`, `author: str = ""` (stripped, ≤ 100). `class Reply(BaseModel)`: `option: str | None = None`, `text: str | None = None`, `author: str | None = None` (≤ 100).
- Response models: `class ArticleList(BaseModel)`: `items: list[ArticleSummary]`, `counters: Counters`; `class ArticleDetail(BaseModel)`: `article: Article`, `messages: list[ChatMessage]`.
- Endpoints (unknown id → 404 everywhere; a malformed UUID → 422 from FastAPI):
  - `GET /api/articles?q=&sort=` (`sort` default `date_desc`) → `ArticleList`
  - `POST /api/articles` → 201 `Article`. Company not in `tone.companies()` → 422. Models from the current settings (`settings_from_data`), then `repo.create_article`, then `manager.start`.
  - `GET /api/articles/{id}` → `ArticleDetail`
  - `POST /api/articles/{id}/reply` body `Reply` → 202 `Article`; `Conflict` → 409; `BadReply` → 422
  - `POST /api/articles/{id}/retry` → 202 `Article`; `Conflict` → 409
  - `POST /api/articles/{id}/cancel` → 200 `Article`; `Conflict` → 409
  - `DELETE /api/articles/{id}` → 204; unknown → 404; `Conflict` (a reply or retry is being taken at that moment) → 409
  - `GET /api/articles/{id}/export.md` → `text/markdown; charset=utf-8`, `Content-Disposition: attachment; filename="<slug>.md"` (slug: lower-case title, runs of non `[a-z0-9]` → `-`, trimmed, ≤ 80 chars, `article` if empty). Body: front matter, then `article_md`. 409 when `article_md` is empty. Front matter values are JSON-encoded strings (valid YAML, safe for quotes and colons):

```
---
title: "<title>"
date: "<completed_at or created_at, YYYY-MM-DD>"
author: "<author>"
company: "<company>"
words: <word_count>
sources:
  - "<url>"
---

<article_md>
```

- [ ] **Step 1: Write the failing tests**

```python
pytestmark = pytest.mark.pg

async def create(c, **kw):
    body = {"topic": "AI video", "company": "streameye", "author": "Nick", **kw}
    return await c.post("/api/articles", json=body)

async def settle(deps, article_id):
    await deps.manager.wait(UUID(article_id))

async def test_create_runs_to_plan(make_client):
    async with make_client(script()) as (c, deps):
        r = await create(c); assert r.status_code == 201
        aid = r.json()["id"]; await settle(deps, aid)
        d = (await c.get(f"/api/articles/{aid}")).json()
        assert d["article"]["status"] == "needs_input"
        assert d["article"]["pending_interrupt"]["kind"] == "plan_approval"
        assert d["messages"][-1]["options"][0]["id"] == "approve"

async def test_create_validation(make_client):
    async with make_client() as (c, deps):
        assert (await create(c, company="../secret")).status_code == 422
        assert (await create(c, company="acme")).status_code == 422
        assert (await create(c, topic="   ")).status_code == 422

async def test_full_flow_and_export(make_client):
    # create → plan; reply approve → 202; settle → completed; export.md:
    # 200, content-type text/markdown, attachment filename "ai-video.md" (title stays the topic:
    # "ARTICLE" has no H1), body starts with '---\ntitle: "AI video"' and ends with "ARTICLE\n"

async def test_reply_rejects_bad_payloads(make_client):
    # at plan approval: {"option": "nope"} → 422; {} → 422; at finished: {"option": "cancel"} → 422;
    # messages count unchanged after each

async def test_reply_retry_cancel_conflicts(make_client):
    # retry on needs_input → 409; cancel on completed → 409; reply on cancelled → 409

async def test_delete_article(make_client):
    # create → plan; DELETE → 204; GET → 404; DELETE again → 404; list no longer has it

async def test_list_counters_and_404(make_client):
    # two articles; GET /api/articles → 2 items, counters total 2; ?q=nomatch → 0 items;
    # GET /api/articles/<random uuid> → 404; export on needs_input article → 409
```

- [ ] **Step 2: Run to see them fail** — `uv run pytest tests/api/test_articles_api.py -q` → FAIL (404s).
- [ ] **Step 3: Implement the router**
- [ ] **Step 4: Run** — `uv run pytest tests/api -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(api): article endpoints, replies, retry, cancel, delete, Markdown export"`

---

### Task 10: Live event stream (SSE)

**Files:**
- Create: `backend/src/blog_agent/api/events.py`
- Test: `backend/tests/api/test_events_api.py` (`@pytest.mark.pg`)

**Interfaces:**
- Produces: `async def event_stream(deps: AppDeps, article_id: UUID, *, heartbeat_s: float = 15) -> AsyncIterator[str]`. It subscribes **first**, then reads the snapshot, so no change between the two is lost. Order: `event: snapshot` with `ArticleDetail` JSON; then every bus event as `event: <kind>\ndata: <json>\n\n`, ending the stream after a `deleted` event; a `: ping\n\n` comment after `heartbeat_s` without events. It unsubscribes when the generator is closed.
- Test fixture (`tests/api/conftest.py`): `deps_with_article` → `(deps, article_id)`, from `make_deps()` plus one created, not started, article.
- Endpoint: `GET /api/articles/{id}/events` → 404 for an unknown article (checked before streaming starts), else `StreamingResponse(event_stream(...), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})`.
- SSE frames: `data` is one line of compact JSON (`json.dumps(..., separators=(",", ":"))`, default `str` for UUID/datetime via pydantic `model_dump(mode="json")`).

The generator is tested directly. httpx's `ASGITransport` buffers the whole response, so an endless stream can't be read through it.

- [ ] **Step 1: Write the failing tests**

```python
pytestmark = pytest.mark.pg

async def test_stream_starts_with_snapshot_then_events(deps_with_article):
    deps, aid = deps_with_article
    gen = event_stream(deps, aid, heartbeat_s=0.05)
    first = await anext(gen)
    assert first.startswith("event: snapshot\ndata: {")
    deps.bus.publish(aid, "progress", {"text": "Found 3 sources"})
    assert await anext(gen) == 'event: progress\ndata: {"text":"Found 3 sources"}\n\n'
    assert await anext(gen) == ": ping\n\n"
    await gen.aclose()
    assert deps.bus.subscriber_count(aid) == 0

async def test_stream_ends_after_deleted(deps_with_article):
    deps, aid = deps_with_article
    gen = event_stream(deps, aid, heartbeat_s=5)
    await anext(gen)
    deps.bus.publish(aid, "deleted", {})
    assert await anext(gen) == "event: deleted\ndata: {}\n\n"
    with pytest.raises(StopAsyncIteration):
        await anext(gen)

async def test_events_endpoint_404(make_client):
    async with make_client() as (c, deps):
        assert (await c.get(f"/api/articles/{uuid4()}/events")).status_code == 404
```

- [ ] **Step 2: Run to see them fail** — `uv run pytest tests/api/test_events_api.py -q` → FAIL (ImportError).
- [ ] **Step 3: Implement `event_stream` and the route**
- [ ] **Step 4: Run** — `uv run pytest tests/api -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(api): SSE stream per article with snapshot and heartbeat"`

---

### Task 11: Dev run, compose hardening, docs, live check

**Files:**
- Modify: `deploy/docker-compose.yml` (`ports: - "127.0.0.1:5433:5432"`)
- Modify: `.env.example` (add `MAX_CONCURRENT_RUNS=2` with a one-line comment)
- Create: `docs/api.md` (how to run the API in dev and a `curl` walk-through: create, watch events, approve, export)
- Modify: `CLAUDE.md` (Status, Next steps: Plan 2 built; the Plan 3 build notes this plan creates, e.g. the event types, `pending_kind`, hide Cancel once `completed_at` is set, hide "Retry without thinking" for `write`/`write_with_feedback`, where to show spend: article cost and the month's usage)
- Test: `backend/tests/api/test_live_api.py` (`@pytest.mark.live`, `@pytest.mark.pg`)

**Interfaces:**
- Dev command (in `docs/api.md`): `cd backend && uv run uvicorn blog_agent.api.app:app --reload --port 8000 --workers 1`. Note that `--reload` restarts the process, so a running article ends "Interrupted by a server restart" and needs Retry.
- The live test wires `open_app_deps`-style deps on `TEST_DATABASE_URL` with the real models, Tavily and crawl farm, creates one article, waits up to 15 minutes for `needs_input`, and asserts `pending_interrupt.kind == "plan_approval"` and `plan_md` is non-empty. It never uses `DATABASE_URL`.

- [ ] **Step 1: Write the live test** (as described; run it in Step 4)
- [ ] **Step 2: Compose, `.env.example`, `docs/api.md`, `CLAUDE.md`**
- [ ] **Step 3: Whole suite and lint**

Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check .`
Expected: all pass, none of the new `pg` tests skipped.

- [ ] **Step 4: Live check (owner present; uses real models and Tavily credit)**

Run: `uv run pytest -m live tests/api/test_live_api.py -q`
Expected: PASS. Then start the dev server against `blog` and follow `docs/api.md` with `curl` to a finished article.

- [ ] **Step 5: Commit**

```bash
git add deploy/docker-compose.yml .env.example docs/api.md CLAUDE.md backend/tests/api/test_live_api.py
git commit -m "docs: API dev run and curl walk-through; bind Postgres to localhost"
```
