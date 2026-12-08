# Plan 1 · Graph package Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the notebook prototype into an installable, tested Python package (`blog_agent`) whose LangGraph graph runs against any OpenAI-compatible model server (local or OpenAI) or Claude through the Anthropic SDK, checkpoints to Postgres, asks the human through `interrupt()` gates, and can be driven end to end from a terminal CLI.

**Architecture:** `backend/src/blog_agent` holds research tools (Tavily, crawl farm, text helpers), an LLM layer (model registry read from `models.json` → provider adapter (`openai_compatible` or `anthropic`) → one `LLMClient` that handles empty output), and the graph (states, prompts, nodes, three gate nodes, builder). All dependencies reach nodes through the LangGraph runtime context (`RunContext`), so tests swap in fakes. A small CLI runs a thread against Postgres and answers interrupts in the terminal; the API (Plan 2) will reuse everything except the CLI.

**Tech Stack:** Python 3.12, uv, LangGraph + `langgraph-checkpoint-postgres`, `langchain-openai`, `anthropic` (with the Bedrock extra), pydantic v2 + pydantic-settings, `tavily-python`, aiohttp, trafilatura, BeautifulSoup, pdfplumber; tests: pytest, pytest-asyncio, respx, aioresponses; ruff. Postgres 17 in OrbStack via Docker Compose.

**Spec:** `docs/plans/2026-12-07-technical-design.md` (§4–§7, §13). Prototype source to port: `docs/reference/prototype_graph.py` (notebook cells, internal hosts scrubbed). Product decisions: `CLAUDE.md` "Phase 1 decisions".

### Plan series
1. **This plan:** graph package + CLI (acceptance: a real article written from the terminal on the Mac).
2. API + persistence + run manager (FastAPI, app tables, SSE, restart recovery).
3. Next.js UI (DESIGN.md screens).
4. Deployment (local full-stack profile with Caddy; office host migration).
Plans 2–4 are written after this one is approved, so they can use the real interfaces.

## Global Constraints

- Python `>=3.12`; package name `blog_agent`; source under `backend/src/blog_agent`, tests under `backend/tests`; run all commands from `backend/` with `uv run`.
- No IPs, hostnames, keys or office names in code, defaults or committed config. Everything environment-specific comes from `.env` (repo root, git-ignored) or the models file at `MODELS_FILE`. Committed templates: `.env.example`, `deploy/models.example.json`.
- No model server is named or assumed in code. Two providers: `openai_compatible` (any local OpenAI-compatible server, or OpenAI itself) and `anthropic` (Claude through the `anthropic` SDK, Claude API or Bedrock). The models file is read once at startup; adding or removing a model means editing the file and restarting (or rebuilding) the app. No adding or removing models at runtime.
- Run parameter defaults (verbatim from the prototype `ConfigParams`): `max_queries=3, max_results=2, max_selected_queries=3, query_researchers=3, max_cycles=3, doc_relevance_cutoff=0.5, max_feedback_cycles=2`, `instructions` text unchanged; plus `word_target=2000`, `max_doc_chars=12000`.
- Every model call goes through `LLMClient.call`. No node constructs a chat model.
- Nodes never call `interrupt()` directly; only gate nodes do (design §5.2).
- Prompts are ported verbatim from `docs/reference/prototype_graph.py` except where a task names a change.
- Tests never touch the network. Tests that need Postgres are marked `@pytest.mark.pg` and skipped when `TEST_DATABASE_URL` is unset; live tests are marked `@pytest.mark.live` and run only with `-m live`.

## Review Focus

1. **Subgraph state echo.** A compiled subgraph used as a node returns its whole state and the parent re-applies reducers, so list fields duplicate (the prototype already hit this with `result_docs`). `chat_history` must dedupe by turn id like `result_docs` dedupes by URL. Test: Task 9 `test_chat_history_reducer_ignores_echo` and Task 13 `test_history_not_duplicated_across_subgraphs`.
2. **"Change topic" without a new topic.** A click on *Change topic* with an empty reply box must re-ask, not start research on an empty topic. Test: Task 10 `test_gate_reasks_when_text_required`.
3. **One bad page must not sink a search.** In the prototype, a single 401/5xx/timeout from the crawl relay raises inside `asyncio.gather` and kills the node; redirected pages (`finalUrl`) never match their search hit. A failed fetch is marked on the doc (`farm_status="error"`) and the doc falls back to Tavily's `raw_content`, exactly like a login-walled or too-short page (`farm_status="walled"`). Only when the Tavily text is bad too is the doc dropped. Tests: Task 3 `test_fetch_isolates_failures`, `test_fetch_keys_by_requested_url`; Task 11 `test_searcher_falls_back_to_tavily_on_fetch_error`, `test_searcher_falls_back_to_tavily_when_walled`.
4. **Resume in a fresh process.** A run paused at plan approval must resume correctly from Postgres in a new process with a new graph instance (this is what a server restart looks like). Test: Task 13 `test_resume_from_postgres_in_new_graph`.
5. **Unbounded inner research loop.** The prototype's `analyser → deep_researcher → additional_search → analyser` loop has no limit. It must share `research_round` with the outer loop and end in the max-cycles question. Test: Task 12 `test_analyser_stops_researching_at_round_limit`.

---

### Task 1: Project scaffold, settings and local Postgres

**Files:**
- Create: `backend/pyproject.toml`, `backend/src/blog_agent/__init__.py`, `backend/src/blog_agent/config.py`
- Create: `backend/tests/conftest.py`, `backend/tests/test_config.py`
- Create: `.env.example`, `deploy/docker-compose.yml`, `deploy/models.example.json`
- `.gitignore` already covers `.venv/` and `deploy/models.json`

**Interfaces:**
- Produces: `class EnvSettings(BaseSettings)` with fields `database_url: str`, `models_file: Path`, `tavily_api_key: SecretStr`, `crawl_farm_url: str`, `crawl_farm_key: SecretStr`, `tone_samples_dir: Path`, `app_env: Literal["dev","prod"] = "dev"`; `def load_settings() -> EnvSettings` (reads `<repo root>/.env` then the environment); `REPO_ROOT: Path`.

- [ ] **Step 1: Create the uv project**

Run: `cd backend && uv init --package --name blog-agent --python 3.12 .` then
`uv add langgraph langgraph-checkpoint-postgres "psycopg[binary,pool]" langchain-openai langchain-core "anthropic[bedrock]" pydantic pydantic-settings tavily-python aiohttp beautifulsoup4 trafilatura pdfplumber` (check the Bedrock extra's name in the `anthropic` README at build time) and
`uv add --dev pytest pytest-asyncio respx aioresponses ruff`.
In `pyproject.toml` set `[tool.pytest.ini_options] asyncio_mode = "auto"`, `markers = ["pg: needs TEST_DATABASE_URL", "live: hits real services"]`, `addopts = "-m 'not live'"`, and a script entry `blog-agent = "blog_agent.cli:main"` (module arrives in Task 14).
Expected: `uv run python -c "import blog_agent"` exits 0.

- [ ] **Step 2: Write the failing settings test**

```python
def test_settings_read_env(monkeypatch, tmp_path):
    for k, v in {"DATABASE_URL": "postgresql://u:p@localhost:5433/blog",
                 "MODELS_FILE": str(tmp_path / "models.json"),
                 "TAVILY_API_KEY": "t", "CRAWL_FARM_URL": "https://relay.example/fetch-html",
                 "CRAWL_FARM_KEY": "k", "TONE_SAMPLES_DIR": str(tmp_path)}.items():
        monkeypatch.setenv(k, v)
    s = load_settings()
    assert s.crawl_farm_url == "https://relay.example/fetch-html"
    assert s.crawl_farm_key.get_secret_value() == "k"
    assert s.app_env == "dev"

def test_settings_missing_var_names_it(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    with pytest.raises(ValidationError, match="tavily_api_key"):
        EnvSettings(_env_file=None)
```

- [ ] **Step 3: Run it — FAIL (`load_settings` not defined)**

Run: `uv run pytest tests/test_config.py -v`

- [ ] **Step 4: Implement `config.py`**

`REPO_ROOT = Path(__file__).resolve().parents[3]`; `model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")`.

- [ ] **Step 5: Run it — PASS**

- [ ] **Step 6: Compose file and templates**

`deploy/docker-compose.yml`: project `blog-agent`, one service `db` (`postgres:17.2`, env `POSTGRES_USER=blog`, `POSTGRES_DB=blog`, `POSTGRES_PASSWORD=${POSTGRES_PASSWORD}`, `env_file: ../.env`, port `5433:5432`, named volume `blog_pgdata`, healthcheck `pg_isready -U blog`, `restart: unless-stopped`, json-file logs `max-size: 10m`, `max-file: "3"`). Plans 2 and 4 add services.
`.env.example`: every `EnvSettings` field plus `POSTGRES_PASSWORD`, `LOCAL_LLM_URL`, `LOCAL_LLM_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (cloud keys only if a cloud model is enabled), `TEST_DATABASE_URL`, `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`; blank values; one comment per line saying where the value comes from.
`deploy/models.example.json`: exactly the example in `docs/models-json.md` (local entry enabled; OpenAI, Claude API and Claude on Bedrock entries with `"enabled": false`). Copy it to `deploy/models.json` (git-ignored) to use it.
Run: `docker compose -f deploy/docker-compose.yml up -d db` (with a local `.env`), then `docker compose -f deploy/docker-compose.yml ps` → `db` is `healthy`.

- [ ] **Step 7: Commit** — `git add backend .env.example deploy .gitignore && git commit -m "chore: scaffold blog_agent package, settings and local Postgres"`

---

### Task 2: Text helpers

**Files:**
- Create: `backend/src/blog_agent/research/__init__.py`, `backend/src/blog_agent/research/text.py`
- Test: `backend/tests/research/test_text.py`

**Interfaces:**
- Produces: `html_to_text(html: str | None) -> str | None`, `normalize_title(title: str | None) -> str`, `is_bad(text: str | None) -> bool`, `clean_text(text: str | None, min_words: int = 3) -> str | None`, `format_docs(docs: Sequence[ResearchDoc], max_doc_chars: int) -> str`, constants `WALL_MARKERS`, `MIN_CHARS = 800`. Port bodies from prototype cell 8. Define `ResearchDoc` (TypedDict) in `research/types.py` in this task: `title: str, url: str, content: str, score: float, published_date: str | None, raw: str, raw_source: Literal["farm","tavily"], farm_status: Literal["ok","error","walled"]` (`ok`: farm text used; `error`: the fetch failed; `walled`: the farm page was login-walled or too short. For `error` and `walled`, `raw` is Tavily's text and `raw_source` is `"tavily"`).

- [ ] **Step 1: Write failing tests**

```python
def test_normalize_title_strips_site_suffix():
    assert normalize_title("Nvidia Wins  Big | Reuters") == "nvidia wins big"

def test_is_bad_short_and_walled():
    assert is_bad(None) and is_bad("x" * 799)
    assert is_bad("Sign in to view this post" + "x" * 900)
    assert not is_bad("x" * 800)

def test_clean_text_drops_short_dupes_and_image_tags():
    assert clean_text("Image 3: a cat\nthree word line\nthree word line\nab") == "three word line"

def test_format_docs_caps_each_doc():
    doc = {"title": "T", "url": "https://a.example", "content": "", "score": 0.9,
           "published_date": None, "raw": "y" * 50, "raw_source": "farm", "farm_status": "ok"}
    out = format_docs([doc], max_doc_chars=10)
    assert out == "<title>T</title>\n<link>https://a.example</link>\n<article>yyyyyyyyyy</article>"
```

- [ ] **Step 2: Run — FAIL.** `uv run pytest tests/research/test_text.py -v`
- [ ] **Step 3: Implement** (prototype cell 8; `format_docs` truncates `raw` to `max_doc_chars`).
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(research): port text helpers with per-doc cap`

---

### Task 3: Crawl farm page fetcher

**Files:**
- Create: `backend/src/blog_agent/research/crawl_farm.py`
- Modify: `backend/src/blog_agent/research/types.py`
- Test: `backend/tests/research/test_crawl_farm.py`

**Interfaces:**
- Produces (in `types.py`): `@dataclass FetchedPage(requested_url: str, final_url: str, html: str | None, text: str | None, doc_type: Literal["html","pdf","error"])` and `class PageFetcher(Protocol): async def fetch(self, urls: list[str]) -> dict[str, FetchedPage]` (keyed by **requested** URL, every input URL present).
- Produces: `class CrawlFarmFetcher(PageFetcher)` with `__init__(self, relay_url: str, key: str, *, max_concurrency: int = 3, timeout_s: float = 90)`.

Port from `modules/consolidate_docs.py` (local file, not in git; the behaviour is: `POST relay_url` with JSON `{"url": url, "client": "consolidate-docs"}`, header `Authorization: Bearer <key>`, response JSON `{statusCode, html, finalUrl, slot}`; success when `200 <= statusCode < 300` or `304`). Changes from the original: key and URL come from the constructor; a semaphore limits concurrency; each URL's failure becomes `doc_type="error"` instead of raising; the result keeps the raw `html` (text extraction happens in the searcher with `html_to_text`, which uses trafilatura; the original reduced it to bs4 body text first).

- [ ] **Step 1: Write failing tests** (use `aioresponses`)

```python
async def test_fetch_ok():
    with aioresponses() as m:
        m.post(RELAY, payload={"statusCode": 200, "html": "<html><body><p>hi</p></body></html>", "finalUrl": "https://a.example/x"})
        pages = await CrawlFarmFetcher(RELAY, "k").fetch(["https://a.example/x"])
    assert pages["https://a.example/x"].doc_type == "html"
    assert "hi" in pages["https://a.example/x"].html

async def test_fetch_isolates_failures():
    with aioresponses() as m:
        m.post(RELAY, status=502)
        m.post(RELAY, payload={"statusCode": 200, "html": "<p>ok</p>", "finalUrl": "https://b.example"})
        pages = await CrawlFarmFetcher(RELAY, "k").fetch(["https://a.example", "https://b.example"])
    assert {p.doc_type for p in pages.values()} == {"error", "html"}

async def test_fetch_keys_by_requested_url():
    with aioresponses() as m:
        m.post(RELAY, payload={"statusCode": 200, "html": "<p>ok</p>", "finalUrl": "https://a.example/after-redirect"})
        pages = await CrawlFarmFetcher(RELAY, "k").fetch(["https://a.example/before"])
    assert pages["https://a.example/before"].final_url == "https://a.example/after-redirect"

async def test_site_error_status_is_error():
    with aioresponses() as m:
        m.post(RELAY, payload={"statusCode": 403, "html": "", "finalUrl": "https://a.example"})
        pages = await CrawlFarmFetcher(RELAY, "k").fetch(["https://a.example"])
    assert pages["https://a.example"].doc_type == "error"

async def test_sends_bearer_key():  # assert the recorded request carries "Authorization: Bearer k"
```
(`RELAY = "https://relay.example/fetch-html"`.)

- [ ] **Step 2: Run — FAIL.** `uv run pytest tests/research/test_crawl_farm.py -v`
- [ ] **Step 3: Implement `CrawlFarmFetcher`** (aiohttp `ClientSession`, `asyncio.Semaphore`, `asyncio.gather` over per-URL coroutines that catch `aiohttp.ClientError`, `asyncio.TimeoutError`, `ValueError` and log at WARNING).
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(research): crawl farm fetcher with per-URL isolation`

---

### Task 4: Tavily search client and research fakes

**Files:**
- Create: `backend/src/blog_agent/research/tavily.py`, `backend/tests/fakes.py`
- Modify: `backend/src/blog_agent/research/types.py`
- Test: `backend/tests/research/test_tavily.py`

**Interfaces:**
- Produces (in `types.py`): `class SearchHit(TypedDict): title, url, content: str; score: float; published_date: str | None; raw_content: str | None` and `class SearchClient(Protocol): async def search(self, queries: list[str], *, max_results: int, topic: Literal["general","news"] = "news") -> list[SearchHit]` (flattened across queries).
- Produces: `class TavilySearch(SearchClient)` with `__init__(self, api_key: str)`; uses `AsyncTavilyClient(api_key=...)`, `include_raw_content="text"`, one request per query via `asyncio.gather` (prototype `tavily_search_multiple`).
- Produces (tests): `FakeSearch(hits_per_call: list[list[SearchHit]])` that records calls and returns the next list; `FakeFetcher(pages: dict[str, FetchedPage])`; `make_hit(url, score=0.9, title=None, raw="x"*900) -> SearchHit`.

- [ ] **Step 1: Write failing test** — patch `AsyncTavilyClient.search` with an `AsyncMock` returning `{"results": [hit_a]}` and `{"results": [hit_b]}`; assert `await TavilySearch("k").search(["q1","q2"], max_results=2)` returns `[hit_a, hit_b]` and the mock was awaited with `query="q1", max_results=2, include_raw_content="text", topic="news"`.
- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement** `TavilySearch` and the fakes in `tests/fakes.py`.
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(research): Tavily search client and test fakes`

---

### Task 5: Model registry (`models.json`)

**Files:**
- Create: `backend/src/blog_agent/llm/__init__.py`, `backend/src/blog_agent/llm/types.py`, `backend/src/blog_agent/llm/registry.py`
- Modify: `backend/tests/fakes.py` (add `ep()`)
- Test: `backend/tests/llm/test_registry.py`

**Interfaces:**
- Produces (`types.py`): `Role = Literal["query_gen","query_select","router","analyser","writer","validator"]`; `Message = dict` with keys `role` (`"system"|"user"`) and `content: str`; `ThinkingControl = Literal["chat_template_kwargs","reasoning_effort","anthropic_effort","none"]`; `Effort = Literal["low","medium","high","xhigh","max"]`.
- Produces (`registry.py`): `class ModelEntry(BaseModel)` (`extra="forbid"`, so a typo in the file fails at startup). Fields, defaults and allowed values must match the guide `docs/models-json.md`; if they drift, fix the guide in the same commit:
  - `id: str`: stable key, stored in Settings and on each run.
  - `label: str`: shown in the Settings dropdowns.
  - `provider: Literal["openai_compatible","anthropic"]`.
  - `model: str`: the model id at that provider.
  - `base_url: str | None = None`: required for `openai_compatible`; optional for `anthropic` (unset → the SDK default).
  - `platform: Literal["api","bedrock"] = "api"`: `anthropic` only. `bedrock` needs `aws_region: str | None = None`; AWS credentials come from the usual AWS environment variables.
  - `api_key_env: str | None = None`: the **name** of the env var holding the key, never the key.
  - `local: bool = False`: runs on office/own hardware. Settings uses it for the default choice and the "may cause model reloads" note (design §7.4).
  - `use_for: list[Literal["thinking","fast"]] = ["thinking","fast"]`: which Settings dropdowns list it.
  - `enabled: bool = True`: disabled entries are skipped (lets the example file carry cloud entries).
  - `thinking_control: ThinkingControl = "none"`, `effort_thinking: Effort = "medium"`, `effort_fast: Effort = "low"` (used by `reasoning_effort` and `anthropic_effort`).
  - `max_tokens_thinking: int = 20000`, `max_tokens_fast: int = 4000`, `timeout_s: float = 1800`, `temperature_thinking: float | None = None`, `temperature_fast: float | None = None` (`openai_compatible` only; ignored for `anthropic`).
  - Validation: `openai_compatible` needs `base_url` and must not use `anthropic_effort`; `anthropic` allows only `anthropic_effort` or `none`; `platform="bedrock"` needs `aws_region`.
- Produces: `def load_models(path: Path, env: Mapping[str,str] = os.environ) -> dict[str, ModelEntry]` (file shape `{"models": [ ... ]}`; `${VAR}` expanded in string values before validation; disabled entries dropped; an enabled entry whose `api_key_env` is unset in `env` fails with its name; result keeps file order); `class RegistryError(Exception)`; `@dataclass(frozen=True) ModelChoice(thinking_model: str, fast_model: str)`; `def default_choice(models) -> ModelChoice` (first `local` entry listed for each slot, else the first entry listed for it); `def resolve(role: Role, choice: ModelChoice, models: dict[str, ModelEntry]) -> tuple[ModelEntry, bool]` returning the entry and its default thinking flag (analyser/writer/validator → `thinking_model`, `True`; query_gen/query_select/router → `fast_model`, `False`).

- [ ] **Step 1: Write failing tests**

```python
LOCAL = {"id": "a", "label": "A", "provider": "openai_compatible", "base_url": "${LOCAL_LLM_URL}", "model": "m", "local": True}

def write(tmp_path, *entries):
    p = tmp_path / "models.json"; p.write_text(json.dumps({"models": list(entries)})); return p

def test_env_expansion(tmp_path):
    eps = load_models(write(tmp_path, LOCAL), env={"LOCAL_LLM_URL": "http://gpu.example:8080/v1"})
    assert eps["a"].base_url == "http://gpu.example:8080/v1"

def test_missing_env_var_is_named(tmp_path):
    with pytest.raises(RegistryError, match="LOCAL_LLM_URL"): load_models(write(tmp_path, LOCAL), env={})

def test_missing_api_key_is_named(tmp_path):
    claude = {"id": "c", "label": "C", "provider": "anthropic", "model": "claude-opus-5-5",
              "api_key_env": "ANTHROPIC_API_KEY", "thinking_control": "anthropic_effort"}
    with pytest.raises(RegistryError, match="ANTHROPIC_API_KEY"): load_models(write(tmp_path, claude), env={})

def test_disabled_entries_skipped(tmp_path):
    off = {**LOCAL, "id": "b", "enabled": False, "base_url": "${NOT_SET}"}
    assert list(load_models(write(tmp_path, LOCAL, off), env={"LOCAL_LLM_URL": "u"})) == ["a"]

def test_duplicate_ids_rejected(tmp_path): ...  # RegistryError("duplicate model id: a")
def test_unknown_field_rejected(tmp_path): ...  # {"modle": "x"} → RegistryError naming "modle"
def test_provider_rules(tmp_path):
    ...  # openai_compatible without base_url → error; openai_compatible + anthropic_effort → error;
    ...  # anthropic + chat_template_kwargs → error; anthropic platform "bedrock" without aws_region → error

def test_default_choice_prefers_local():
    ms = {"cloud": ep("cloud", local=False), "gpu": ep("gpu", local=True)}
    assert default_choice(ms) == ModelChoice("gpu", "gpu")

def test_resolve_roles():
    eps = {"big": ep("big"), "small": ep("small")}
    ch = ModelChoice(thinking_model="big", fast_model="small")
    assert resolve("writer", ch, eps) == (eps["big"], True)
    assert resolve("router", ch, eps) == (eps["small"], False)

def test_resolve_unknown_model():
    with pytest.raises(RegistryError, match="unknown model: nope"):
        resolve("writer", ModelChoice("nope", "nope"), {})
```
(`ep(id, **kw)` builds a valid `openai_compatible` `ModelEntry`; it lives in `tests/fakes.py`.)

- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement** (`json.load`, `${VAR}` expansion on string values with `re.sub`, then pydantic validation; wrap `ValidationError` in `RegistryError` with the entry id).
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(llm): model registry from models.json and role resolution`

---

### Task 6: OpenAI-compatible provider adapter

**Files:**
- Create: `backend/src/blog_agent/llm/providers/__init__.py`, `backend/src/blog_agent/llm/providers/openai_compatible.py`
- Modify: `backend/src/blog_agent/llm/types.py`
- Test: `backend/tests/llm/test_openai_compatible.py`

**Interfaces:**
- Consumes: `ModelEntry` (Task 5).
- Produces (`types.py`): `StopReason = Literal["complete","length","refusal","other"]`; `@dataclass LLMResult(text: str, parsed: BaseModel | None, stop: StopReason)`; `class ProviderAdapter(Protocol): async def generate(self, messages: list[Message], *, schema: type[BaseModel] | None, thinking: bool) -> LLMResult`.
- Produces: `def thinking_kwargs(entry: ModelEntry, thinking: bool) -> dict` and `class OpenAICompatibleAdapter(ProviderAdapter)` with `__init__(self, entry: ModelEntry, env: Mapping[str,str] = os.environ)`.

`thinking_kwargs` returns exactly: `chat_template_kwargs` → `{"extra_body": {"chat_template_kwargs": {"enable_thinking": thinking}}}`; `reasoning_effort` → `{"reasoning_effort": entry.effort_thinking if thinking else entry.effort_fast}`; `none` → `{}`. The adapter builds `ChatOpenAI(model=entry.model, base_url=entry.base_url, api_key=<env[entry.api_key_env] or "not-needed">, max_tokens=entry.max_tokens_thinking if thinking else entry.max_tokens_fast, temperature=<matching temperature or omitted>, timeout=entry.timeout_s, max_retries=0, **thinking_kwargs)`, non-streaming. Structured calls use `.with_structured_output(schema, method="json_schema", include_raw=True)`. `stop` maps `finish_reason` `"stop"`→complete, `"length"`→length, `"content_filter"`→refusal, else other. A structured call whose `parsed` is `None` returns `parsed=None` with the raw text, so the client (Task 8) decides. This task also creates `llm/providers/__init__.py` (Task 7 adds `make_adapter` to it).

- [ ] **Step 1: Write failing tests** (mock `POST http://llm.test/v1/chat/completions` with `respx`)

```python
def test_thinking_kwargs():
    assert thinking_kwargs(ep(thinking_control="chat_template_kwargs"), False) == {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}
    assert thinking_kwargs(ep(thinking_control="reasoning_effort"), True) == {"reasoning_effort": "medium"}
    assert thinking_kwargs(ep(thinking_control="none"), True) == {}

async def test_plain_call_sends_thinking_flag_and_maps_stop(respx_mock):
    route = respx_mock.post(".../chat/completions").respond(json=completion("hello", finish="stop"))
    r = await OpenAICompatibleAdapter(ep(thinking_control="chat_template_kwargs")).generate(MSGS, schema=None, thinking=False)
    assert (r.text, r.stop) == ("hello", "complete")
    body = json.loads(route.calls.last.request.content)
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["max_tokens"] == 4000

async def test_length_with_empty_content(respx_mock):
    respx_mock.post(...).respond(json=completion("", finish="length"))
    r = await adapter.generate(MSGS, schema=None, thinking=True)
    assert (r.text, r.stop) == ("", "length")

async def test_structured_parse(respx_mock):
    respx_mock.post(...).respond(json=completion('{"verdict":"write","questions":[]}', finish="stop"))
    r = await adapter.generate(MSGS, schema=DocAnalysisLike, thinking=False)
    assert r.parsed.verdict == "write"
```

- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(llm): OpenAI-compatible adapter with thinking control`

---

### Task 7: Anthropic provider adapter (Claude API and Bedrock)

**Files:**
- Create: `backend/src/blog_agent/llm/providers/anthropic.py`
- Modify: `backend/src/blog_agent/llm/providers/__init__.py`
- Test: `backend/tests/llm/test_anthropic.py`

**Interfaces:**
- Consumes: `ModelEntry` (Task 5); `ProviderAdapter`, `LLMResult`, `StopReason` (Task 6).
- Produces: `class AnthropicAdapter(ProviderAdapter)` with `__init__(self, entry: ModelEntry, env: Mapping[str,str] = os.environ, client: AsyncAnthropic | None = None)` (the `client` argument is for tests); `def anthropic_thinking_kwargs(entry: ModelEntry, thinking: bool) -> dict`.
- Produces (`providers/__init__.py`): `def make_adapter(entry: ModelEntry) -> ProviderAdapter` choosing by `entry.provider`. `LLMClient` (Task 8) uses it as its default `adapter_factory`.

Before writing code, load the `claude-api` skill (Python) and check the current `anthropic` SDK for: the async client, the async Bedrock client class, and `messages.stream(..., output_format=<pydantic model>)` with `get_final_message().parsed_output`. Do not guess SDK names.

Behaviour:
- Client: `platform="api"` → `AsyncAnthropic(api_key=env[api_key_env] if api_key_env else <SDK default credential lookup>, base_url=base_url or SDK default, timeout=timeout_s)`; `platform="bedrock"` → the SDK's async Bedrock (Mantle) client with `aws_region`. Keep the SDK's default retries (they cover 429/529 overload).
- Messages: the `system` message goes into `system=`; the rest go into `messages=`. No `temperature`, `top_p` or `top_k` (current Claude models reject them).
- Thinking (`anthropic_thinking_kwargs`): `anthropic_effort` → `{"thinking": {"type": "adaptive"}, "output_config": {"effort": entry.effort_thinking if thinking else entry.effort_fast}}`; `none` → `{}`. Current Claude models (for example Opus 5.5) do not allow thinking to be switched off, so "thinking off" means the low effort level.
- `max_tokens`: `max_tokens_thinking` or `max_tokens_fast`. Always stream (`messages.stream(...)` → `await stream.get_final_message()`), so long generations don't hit HTTP timeouts.
- Structured output: pass the pydantic schema as `output_format`; `parsed = message.parsed_output` (or `None` if it fails to parse, so the client decides).
- `text` = the joined `text` blocks (thinking blocks ignored). `stop` maps `stop_reason` `end_turn` → complete, `max_tokens` → length, `refusal` → refusal, anything else → other.
- No refusal fallback in Phase 1 (kept simple on purpose): a refusal maps to `refusal` → `LLMRefusal`.
- Prompt caching is not in Phase 1 (the system prompt differs per node, so the sources block is not a shared prefix). Note it for later.

- [ ] **Step 1: Write failing tests** (mock `POST https://api.anthropic.com/v1/messages` with `respx`, answering with an SSE stream; a small `sse_message(text, stop_reason, parsed_json=None)` helper in the test builds the event sequence)

```python
def test_thinking_kwargs():
    e = ep_claude(effort_thinking="high", effort_fast="low")
    assert anthropic_thinking_kwargs(e, True) == {"thinking": {"type": "adaptive"}, "output_config": {"effort": "high"}}
    assert anthropic_thinking_kwargs(e, False)["output_config"] == {"effort": "low"}
    assert anthropic_thinking_kwargs(ep_claude(thinking_control="none"), True) == {}

async def test_system_split_and_no_temperature(respx_mock):
    route = respx_mock.post(MSGS_URL).respond(stream=sse_message("hello", "end_turn"))
    r = await AnthropicAdapter(ep_claude(), env={"ANTHROPIC_API_KEY": "k"}).generate(MSGS, schema=None, thinking=True)
    assert (r.text, r.stop) == ("hello", "complete")
    body = json.loads(route.calls.last.request.content)
    assert body["system"] == MSGS[0]["content"] and body["messages"][0]["role"] == "user"
    assert "temperature" not in body and body["max_tokens"] == 20000

async def test_max_tokens_maps_to_length(respx_mock): ...  # stop_reason "max_tokens", empty text → ("", "length")
async def test_refusal_maps(respx_mock): ...                # stop_reason "refusal" → stop == "refusal"
async def test_structured_parse(respx_mock): ...            # JSON text for DocAnalysisLike → r.parsed.verdict == "write"
def test_make_adapter_dispatch():
    assert isinstance(make_adapter(ep()), OpenAICompatibleAdapter)
    assert isinstance(make_adapter(ep_claude()), AnthropicAdapter)
def test_bedrock_client_chosen(): ...  # platform="bedrock" builds the Bedrock client (no network)

@pytest.mark.live
async def test_live_claude_smoke(): ...  # only if ANTHROPIC_API_KEY is set: one short call, text non-empty
```
(`ep_claude(**kw)` in `tests/fakes.py`: a valid `anthropic` entry, `model="claude-opus-5-5"`, `api_key_env="ANTHROPIC_API_KEY"`, `thinking_control="anthropic_effort"`.)

- [ ] **Step 2: Run — FAIL.** `uv run pytest tests/llm/test_anthropic.py -v`
- [ ] **Step 3: Implement** `AnthropicAdapter` and `make_adapter`.
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(llm): Anthropic adapter for Claude API and Bedrock`

---

### Task 8: `LLMClient` with empty-output handling

**Files:**
- Create: `backend/src/blog_agent/llm/invoke.py`, `backend/src/blog_agent/graph/__init__.py`, `backend/src/blog_agent/graph/progress.py`
- Modify: `backend/tests/fakes.py`
- Test: `backend/tests/llm/test_invoke.py`

**Interfaces:**
- Consumes: `resolve`, `ModelEntry`, `ModelChoice` (Task 5); `ProviderAdapter`, `LLMResult` (Task 6); `make_adapter` (Task 7).
- Produces (`llm/types.py`): `class LLMOutputError(Exception)` with attribute `role: Role`; subclasses `EmptyLLMOutput`, `LLMRefusal`; `class LLMCaller(Protocol)` with the `call` signature below (implemented by `LLMClient` and the test `FakeLLM`).
- Produces (`invoke.py`): `class LLMClient` with `__init__(self, models: dict[str, ModelEntry], choice: ModelChoice, adapter_factory: Callable[[ModelEntry], ProviderAdapter] = make_adapter)` and `async def call(self, role: Role, messages: list[Message], *, schema: type[T] | None = None, thinking: bool | None = None) -> LLMResult`.
- Produces (`graph/progress.py`): `def report(kind: str, **data) -> None` — sends `{"kind": kind, **data}` through `langgraph.config.get_stream_writer()`; silently does nothing outside a graph run.
- Produces (tests): `FakeLLM` (implements the same `call` signature) built from `{role: [LLMResult | Exception, ...]}`, popping in order and recording `(role, thinking, messages)`; helpers `ok(text="", parsed=None)`, `empty()`, `length()`.

Behaviour of `call`: resolve role → `(entry, default_thinking)`; `thinking = default_thinking if thinking is None else thinking`; call the adapter. The result is **bad** when `stop == "length"`, or `text.strip() == ""` and `parsed is None`, or `schema` is given and `parsed is None`. On `stop == "refusal"` raise `LLMRefusal(role)` immediately. On a bad result: `report("llm_retry", role=role, reason=stop)` and, if thinking was on, retry once with `thinking=False` (for Claude that means the low effort level); if thinking was already off, retry once unchanged. A second bad result raises `EmptyLLMOutput(role)`. Adapters are cached per model id.

- [ ] **Step 1: Write failing tests** (use a scripted `FakeAdapter` returning queued `LLMResult`s)

```python
async def test_good_result_passes_through(): ...  # one adapter call, thinking=True for "writer"
async def test_empty_then_ok_retries_without_thinking():
    fa = FakeAdapter([LLMResult("", None, "length"), LLMResult("plan", None, "complete")])
    r = await client(fa).call("analyser", MSGS)
    assert r.text == "plan" and fa.thinking_flags == [True, False]
async def test_twice_empty_raises():
    with pytest.raises(EmptyLLMOutput) as e: await client(FakeAdapter([empty_r, empty_r])).call("validator", MSGS)
    assert e.value.role == "validator"
async def test_schema_without_parse_is_bad(): ...  # parsed None + text "garbage" → retried
async def test_refusal_raises_without_retry(): ...  # one call only
async def test_explicit_thinking_false_used(): ...  # call("writer", MSGS, thinking=False) → flags [False]
def test_report_is_noop_outside_graph(): report("x", a=1)  # no exception
```

- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement** `LLMClient`, `report`, and `FakeLLM` in `tests/fakes.py`.
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(llm): LLMClient with empty-output retry and typed failures`

---

### Task 9: Graph state, run context, prompts, tone samples

**Files:**
- Create: `backend/src/blog_agent/graph/state.py`, `backend/src/blog_agent/graph/context.py`, `backend/src/blog_agent/graph/prompts.py`, `backend/src/blog_agent/tone.py`
- Test: `backend/tests/graph/test_state.py`, `backend/tests/graph/test_prompts.py`, `backend/tests/test_tone.py`

**Interfaces:**
- Produces (`state.py`):
  - Reducers: `queries_reducer` and `docs_reducer` (prototype cell 5, unchanged); `history_reducer(left, right)` appends turns whose `id` is not already present.
  - `class ChatTurn(TypedDict): id: str; text: str; author: str | None; in_reply_to: str` (the question kind it answered).
  - `class Option(TypedDict): id: str; label: str; primary: NotRequired[bool]; needs_text: NotRequired[bool]`.
  - `GateKind = Literal["plan_approval","no_queries","no_relevant_results","all_walled","max_cycles","empty_output","validator_empty","finished"]`.
  - `class PendingQuestion(TypedDict): kind: GateKind; stage: int; message: str; options: list[Option]; details: dict; retry_node: NotRequired[str]`.
  - `class CommonState(TypedDict, total=False)`: `user_topic: str; company: str; result_docs: Annotated[list[ResearchDoc], docs_reducer]; article_plan: str; final_article: str; additional_questions: list[str]; selected_queries: list[str]; research_round: int; max_cycles_bonus: int; relevance_cutoff_override: float | None; chat_history: Annotated[list[ChatTurn], history_reducer]; pending: PendingQuestion | None; thinking_off_once: bool`.
  - `ResearcherState(CommonState)`: `+ queries: Annotated[list[str], queries_reducer]`.
  - `WriterState(CommonState)`: `+ plan_feedback: str; plan_draft: int; force_plan: bool`.
  - `ValidatorState(CommonState)`: `+ feedback: str; feedback_cycles: int; reached_max_feedbacks: bool; last_validator_feedback: str; human_feedback: str`.
  - `ResearcherState` also carries the writer/validator keys it must pass through (`feedback_cycles`, `reached_max_feedbacks`, `last_validator_feedback`, `human_feedback`, `force_plan`, `plan_draft`, `plan_feedback`).
  - `def research_limit(state, params) -> int` = `params.max_cycles + state.get("max_cycles_bonus", 0)`.
- Produces (`context.py`): `@dataclass(frozen=True) RunParams` with the Global Constraints defaults and `instructions` verbatim from prototype cell 17; `@dataclass(frozen=True) RunContext(params: RunParams, llm: LLMCaller, search: SearchClient, fetcher: PageFetcher, tone: ToneLibrary, today: date)`.
- Produces (`prompts.py`): message builders returning `list[Message]`, text ported verbatim from the prototype:
  `series_queries_prompt(topic, n, today)` (cell 19, but ask for JSON per the schema instead of `::`), `query_select_prompt(topic, queries, k)` (cell 21), `analyser_prompt(topic, docs_text, word_target, *, previous_plan="", plan_feedback="", force_plan=False, chat_notes="")` (cell 26; "2000 words" → `word_target`; when `plan_feedback` is set, add the previous plan and "Revise the plan using this editor feedback"; when `force_plan` is set, add "You must produce a plan from the material you have. Questions are not allowed."), `write_check_prompt(plan, docs_text)`, `deep_research_prompt(questions, today)` (JSON instead of `::`), `write_prompt(plan, docs_text, tone_samples, instructions, chat_notes)`, `validator_prompt(plan, article, instructions)` (cell 32), `write_with_feedback_prompt(feedback, article, plan, docs_text, chat_notes)`, `router_prompt(question_message, options, reply_text)`; and `chat_notes(history: list[ChatTurn]) -> str` ("Notes from the editor in chat:\n- <text>" per turn; `""` when empty). Pydantic schemas: `QuerySelection`, `ArticlePlan`, `DocAnalysis` (verbatim, cells 6/26), new `ResearchQueries(queries: list[str] = Field(max_length=5))`, `RoutedReply(option: str)`.
- Produces (`tone.py`): `@dataclass ToneSample(title: str, body: str)`; `def normalize_sample(path: Path, raw: str) -> ToneSample`; `class ToneLibrary(root: Path)` with `sample(company: str, k: int = 5, rng: random.Random | None = None) -> list[ToneSample]` reading `root/<company lowercased>/*.md`, falling back to `root/default/*.md`, returning `[]` if neither exists. Every file goes through `normalize_sample`, because the two companies store titles differently (Streameye: title in the file name; Chromeye: title inside the Markdown):
  0. A leading UTF-8 byte-order mark is stripped (several Streameye files have one).
  1. YAML front matter (`---` … `---` at the top) is removed; its `title:` value (quotes stripped) is the title if present. Parsed with a regex, no YAML library.
  2. Otherwise, if the first non-empty line is a level-1 heading (`# Title`), that is the title and the line is removed from the body.
  3. Otherwise the title is the file stem with `_` and `-` → space.
  4. Body: stripped, runs of 3+ blank lines collapsed to one blank line.
  Checked 2026-12-08 against the real samples (`blog_samples/`, git-ignored): all 43 Chromeye files have front matter with `title:` (plus `date`, `categories`, `tags`, all dropped); Streameye's 46 have no front matter, the title is the file name (`Title_Case_With_Underscores`), two start with an all-caps `# ` heading (rule 2 takes it), others start with `##`/`###` (kept in the body).
- Produces (`prompts.py`): `def format_tone_samples(samples: list[ToneSample]) -> str`: each as `<article>\n# {title}\n\n{body}\n</article>`, joined by a blank line (the prototype's shape, so every sample looks the same to the writer whatever its source).

- [ ] **Step 1: Write failing tests**

```python
def test_docs_reducer_dedupes_by_url(): ...  # prototype behaviour
def test_queries_reducer_none_resets(): assert queries_reducer(["a"], None) == []
def test_chat_history_reducer_ignores_echo():
    t = {"id": "1", "text": "hi", "author": None, "in_reply_to": "plan_approval"}
    assert history_reducer([t], [t]) == [t]

def test_write_prompt_includes_tone_and_notes():
    msgs = write_prompt("PLAN", "DOCS", [ToneSample("a b", "TONE")], "- rule", "Notes from the editor in chat:\n- shorter")
    assert "PLAN" in msgs[1]["content"] and "TONE" in msgs[1]["content"] and "shorter" in msgs[1]["content"]
    assert "- rule" in msgs[0]["content"]
def test_write_prompt_without_tone_omits_section(): ...  # no "<article>" tone wrapper when []
def test_analyser_prompt_uses_word_target(): assert "1500 words" in analyser_prompt("t", "d", 1500)[0]["content"]

def test_tone_company_then_default(tmp_path):
    (tmp_path / "streameye").mkdir(); (tmp_path / "streameye" / "a_post.md").write_text("S")
    (tmp_path / "default").mkdir(); (tmp_path / "default" / "d.md").write_text("D")
    lib = ToneLibrary(tmp_path)
    assert [s.body for s in lib.sample("Streameye")] == ["S"]
    assert [s.body for s in lib.sample("Chromeye")] == ["D"]
    assert lib.sample("Streameye")[0].title == "a post"
def test_bom_stripped():
    assert normalize_sample(Path("a_b.md"), "\ufeffBody") == ToneSample("a b", "Body")
def test_h2_is_not_a_title():
    assert normalize_sample(Path("a_b.md"), "## Sub\nBody") == ToneSample("a b", "## Sub\nBody")
def test_title_from_file_name():   # Streameye style
    assert normalize_sample(Path("my_great-post.md"), "Body") == ToneSample("my great post", "Body")
def test_title_from_h1():          # Chromeye style
    assert normalize_sample(Path("x.md"), "\n# Real Title\n\nBody\n\n\n\nMore") == ToneSample("Real Title", "Body\n\nMore")
def test_title_from_front_matter():
    raw = '---\ntitle: "Real Title"\ndate: 2026-01-01\n---\n# Other\nBody'
    assert normalize_sample(Path("x.md"), raw) == ToneSample("Real Title", "# Other\nBody")
def test_front_matter_without_title_uses_h1():
    assert normalize_sample(Path("x.md"), "---\ndate: 1\n---\n# H\nB").title == "H"
def test_format_tone_samples_same_shape():
    out = format_tone_samples([ToneSample("A", "a"), ToneSample("B", "b")])
    assert out == "<article>\n# A\n\na\n</article>\n\n<article>\n# B\n\nb\n</article>"
def test_tone_samples_at_most_k(tmp_path): ...  # 7 files, k=5 → 5, seeded rng deterministic
def test_tone_missing_root_returns_empty(tmp_path): assert ToneLibrary(tmp_path / "nope").sample("x") == []
```

- [ ] **Step 2: Run — FAIL.** `uv run pytest tests/graph/test_state.py tests/graph/test_prompts.py tests/test_tone.py -v`
- [ ] **Step 3: Implement** the four modules.
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(graph): state, run context, prompts and tone library`

---

### Task 10: Gates and reply routing

**Files:**
- Create: `backend/src/blog_agent/graph/hitl.py`
- Test: `backend/tests/graph/test_hitl.py`

**Interfaces:**
- Consumes: `PendingQuestion`, `Option`, `ChatTurn` (Task 9); `LLMClient.call` (Task 8); `router_prompt`, `RoutedReply` (Task 9).
- Produces:
  - Option id constants: `APPROVE, CANCEL, CHANGE_TOPIC, RETRY, RETRY_NO_THINKING, LOWER_CUTOFF, WRITE_ANYWAY, ONE_MORE_ROUND, OVERRIDE, FINISH, FEEDBACK` (string values equal to the lowercase names).
  - `class HumanReply(TypedDict, total=False): option: str | None; text: str | None; author: str | None` — the value passed to `Command(resume=...)`.
  - `@dataclass(frozen=True) HumanChoice(option: str, text: str | None)`.
  - `class RunCancelled(Exception)`.
  - `def question(kind, stage, message, options, details=None, retry_node=None) -> PendingQuestion` and ready-made option lists: `PLAN_OPTIONS`, `NO_QUERIES_OPTIONS`, `NO_RELEVANT_OPTIONS`, `ALL_WALLED_OPTIONS`, `MAX_CYCLES_OPTIONS`, `EMPTY_OUTPUT_OPTIONS`, `VALIDATOR_EMPTY_OPTIONS` (labels and order from CLAUDE.md "Recoverable failures"; `CHANGE_TOPIC` and `OVERRIDE` have `needs_text=True`; the first option of the failure lists is `primary`).
  - `async def resolve_reply(reply: HumanReply, q: PendingQuestion, llm) -> HumanChoice | None`: a known `option` wins (keeps `text`); text with no option → if `q["options"]` is empty, `HumanChoice(FEEDBACK, text)`; else ask the `router` role with `RoutedReply` (allowed values: option ids + `"feedback"`) and return it, or `None` if the model's answer is not allowed; nothing usable → `None`.
  - `Handler = Callable[[dict, HumanChoice, RunContext], Command]`; `def make_gate(name: str, handlers: Mapping[GateKind, Handler]) -> Callable` returning an async node. The node: `reply = interrupt(state["pending"])`; resolve; on `None` or a `needs_text` option without text → `Command(goto=name, update={"pending": <same question with message prefixed "I need a bit more: ">, "chat_history": [turn]})`; on `CANCEL` → raise `RunCancelled`; otherwise call the handler and return its `Command` with `chat_history: [turn]` and `pending: None` added to its update (for a `Command.PARENT` handler the additions go into that same command). `turn = ChatTurn(id=uuid4().hex, text=reply text or the option label, author=reply author, in_reply_to=kind)`.

- [ ] **Step 1: Write failing tests** — build a tiny `StateGraph(CommonState)` with node `ask` (sets `pending` to a `question("no_relevant_results", 1, "…", NO_RELEVANT_OPTIONS)` and goes to `gate`), the gate, and two marker nodes `retried`/`changed`; compile with `InMemorySaver`, pass `context=RunContext(..., llm=FakeLLM(...))`.

```python
async def test_gate_interrupts_with_payload():
    out = await g.ainvoke({"user_topic": "t"}, cfg, context=ctx)
    assert out["__interrupt__"][0].value["kind"] == "no_relevant_results"

async def test_button_reply_routes(): ...  # resume {"option": "retry"} → reaches "retried"; pending is None
async def test_free_text_routed_by_model():
    ctx.llm = FakeLLM({"router": [ok(parsed=RoutedReply(option="retry"))]})
    ...  # resume {"text": "just try again"} → "retried"
async def test_gate_reasks_when_text_required():
    ...  # resume {"option": "change_topic"} (no text) → interrupted again, message starts "I need a bit more"
async def test_unroutable_text_reasks(): ...  # router returns option "banana" → interrupted again
async def test_cancel_raises(): ...  # resume {"option": "cancel"} → pytest.raises(RunCancelled)
async def test_reply_recorded_in_history(): ...  # chat_history[-1]["text"] == "just try again"
```

- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement `hitl.py`.**
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(graph): gate nodes and reply routing`

---

### Task 11: Research nodes

**Files:**
- Create: `backend/src/blog_agent/graph/nodes/__init__.py`, `backend/src/blog_agent/graph/nodes/research.py`
- Test: `backend/tests/graph/nodes/test_research.py`

**Interfaces:**
- Consumes: Tasks 2–4, 8–10.
- Produces:
  - `async def start_research(state) -> dict` — returns `{"queries": None}` (reset) plus `{"research_round": 1}` when `research_round` is unset; invariant raise `ValueError("Missing topic")` when `user_topic` is empty.
  - `def start_query_search(state, runtime) -> list[Send]` — round 1: `query_researchers` × `Send("series_queries", {"topic": user_topic})`; later rounds: one `Send` per `additional_questions` item; invariant raise when a later round has no questions (prototype cell 19).
  - `async def series_queries(state: {"topic": str}, runtime) -> dict` — role `query_gen`, schema `ResearchQueries`; returns `{"queries": [...]}`; on `LLMOutputError` returns `{"queries": []}` and logs (a sibling branch may still succeed).
  - `async def query_select(state, runtime) -> Command` — prototype cell 21 with role `query_select`/`QuerySelection`; empty queries → `pending=question("no_queries", 1, …)` → `main_gate`; `LLMOutputError` → `empty_output` question with `retry_node="query_select"` → `main_gate`; success → `selected_queries`, goto `tavily_searcher`. Honours `thinking_off_once` (passes `thinking=False`, resets it).
  - `def make_searcher(gate: str, next_node: str) -> async node` used twice: main graph `tavily_searcher` (gate `main_gate`, next `writer_graph`) and writer `additional_search` (gate `writer_gate`, next `analyser`). Logic from prototype cell 21 with these changes: cutoff = `relevance_cutoff_override` or `params.doc_relevance_cutoff`; nothing above cutoff → `no_relevant_results` question whose `details` = `{"cutoff", "total_results", "best": top 3 [{title, url, score}], "queries": selected_queries}`; text from `html_to_text(page.html)` for farm pages (PDF pages use `page.text`). Each doc is marked: farm text good → `farm_status="ok"`, `raw_source="farm"`; fetch failed (`doc_type="error"`, or the URL missing from the result) → `farm_status="error"`; farm text `is_bad` (login wall, too short) → `farm_status="walled"`. For `error` and `walled` the doc uses Tavily's cleaned `raw_content` (`raw_source="tavily"`, `None` counts as bad), logged at INFO with the URL. Docs where the Tavily text is also `is_bad` are **dropped**; none left → `all_walled` question; success → `report("sources_found", count=n, tavily_fallbacks=<docs with farm_status != "ok">)` and `Command(goto=next_node, update={"result_docs": docs})`.
  - Search-failure handlers for gates: `def search_failure_handlers(search_node: str, *, in_subgraph: bool) -> dict[GateKind, Handler]` covering `no_relevant_results` (`RETRY` → search node; `LOWER_CUTOFF` → `relevance_cutoff_override = max(0.1, round(current - 0.1, 2))`, search node; `CHANGE_TOPIC` → `start_research` with `user_topic=text, research_round=1, additional_questions=[], relevance_cutoff_override=None`, using `graph=Command.PARENT` when `in_subgraph`) and `all_walled` (`RETRY`, `CHANGE_TOPIC`); and `no_queries_handlers()` (`RETRY` → `start_research`; `CHANGE_TOPIC` as above).

- [ ] **Step 1: Write failing tests** (call nodes directly with a `Runtime`-like stub exposing `.context`; `FakeSearch`/`FakeFetcher`/`FakeLLM`)

```python
async def test_series_queries_structured(): ...  # FakeLLM query_gen → ResearchQueries(["a","b"]) → {"queries": ["a","b"]}
async def test_series_queries_empty_output_yields_none(): ...  # EmptyLLMOutput → {"queries": []}
async def test_query_select_no_queries_asks(): ...  # parsed QuerySelection(has_relevant_queries=False) → goto main_gate, pending.kind == "no_queries"
async def test_searcher_below_cutoff_asks_with_details():
    cmd = await searcher(state, rt(search=FakeSearch([[make_hit("u1", 0.3), make_hit("u2", 0.4)]])))
    assert cmd.goto == "main_gate"
    d = cmd.update["pending"]["details"]
    assert d["cutoff"] == 0.5 and d["best"][0]["url"] == "u2" and d["total_results"] == 2
async def test_searcher_uses_cutoff_override(): ...  # override 0.2 → hits at 0.3 pass
async def test_searcher_prefers_farm_text(): ...  # good farm page → raw_source "farm", farm_status "ok"
async def test_searcher_falls_back_to_tavily_on_fetch_error(): ...  # FetchedPage doc_type "error" → raw_source "tavily", farm_status "error", raw == cleaned Tavily text
async def test_searcher_falls_back_to_tavily_when_walled(): ...  # farm text "Sign in to view…" → farm_status "walled", Tavily text used
async def test_searcher_drops_doc_when_both_bad(): ...  # fetch error + Tavily raw_content None → doc dropped
async def test_searcher_drops_walled_and_asks_when_none_left(): ...  # kind "all_walled"
async def test_searcher_dedupes_titles(): ...
def test_lower_cutoff_floor(): ...  # current 0.15 → 0.1; current 0.5 → 0.4
def test_change_topic_from_subgraph_targets_parent():
    cmd = search_failure_handlers("additional_search", in_subgraph=True)["no_relevant_results"](state, HumanChoice("change_topic", "new t"), ctx)
    assert cmd.graph == Command.PARENT and cmd.goto == "start_research" and cmd.update["user_topic"] == "new t"
```

- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement `research.py`.**
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(graph): research nodes with failure questions`

---

### Task 12: Writer and validator nodes

**Files:**
- Create: `backend/src/blog_agent/graph/nodes/writer.py`, `backend/src/blog_agent/graph/nodes/validator.py`
- Test: `backend/tests/graph/nodes/test_writer.py`, `backend/tests/graph/nodes/test_validator.py`

**Interfaces:**
- Consumes: Tasks 8–11.
- Produces (`writer.py`):
  - `async def analyser(state, runtime) -> Command` — role `analyser`, schema `ArticlePlan`, prompt `analyser_prompt(...)` with `previous_plan`/`plan_feedback`/`force_plan`/`chat_notes`. Plan → update `article_plan`, `plan_draft += 1`, `plan_feedback=""`, `force_plan=False`, `pending=question("plan_approval", 2, "Here is the plan. Approve it, or tell me what to change.", PLAN_OPTIONS, details={"plan", "draft", "sources": len(result_docs), "word_target"})` → `writer_gate`. Questions and `research_round < research_limit` → `additional_questions`, goto `deep_researcher`. Questions at the limit → `Command(goto=END, update={"additional_questions": q})` (ends the subgraph with no article; the appraiser asks). `LLMOutputError` → `empty_output` question, `retry_node="analyser"` → `writer_gate`. Invariant raises from the prototype stay.
  - `async def deep_researcher(state, runtime) -> dict` — role `query_gen`, schema `ResearchQueries`; returns `{"selected_queries": queries, "research_round": round + 1}` and `report("research_round", round=round + 1)`; empty list → invariant `ValueError("No queries for the additional questions")`; `LLMOutputError` → `empty_output` question → `writer_gate` (`retry_node="deep_researcher"`).
  - `async def write_check(state, runtime) -> Command` — prototype cell 26, role `analyser`, schema `DocAnalysis`; `write` → goto `write`; `research` with questions → `Command(goto=END, update={"additional_questions": q})`; `LLMOutputError` → `empty_output` → `writer_gate`.
  - `async def write(state, runtime) -> Command | dict` — role `writer`; tone from `ctx.tone.sample(state["company"])`; returns `{"final_article": text}`; `LLMOutputError` → `empty_output` → `writer_gate`.
  - `def writer_gate_handlers() -> dict[GateKind, Handler]`: `plan_approval` (`APPROVE` → `write_check`; `FEEDBACK` → `analyser` with `plan_feedback=text`), `empty_output` (`RETRY` → `retry_node`; `RETRY_NO_THINKING` → `retry_node` with `thinking_off_once=True`), plus `search_failure_handlers("additional_search", in_subgraph=True)`.
- Produces (`validator.py`):
  - `async def validator(state, runtime) -> Command` — prototype cell 32 with role `validator`; `report("validator_cycle", cycle=feedback_cycles + 1, of=max_feedback_cycles)`; `_PASS_` → `END`; at `max_feedback_cycles` → `END` with `reached_max_feedbacks=True, last_validator_feedback=<text>`; else `feedback`, `feedback_cycles + 1`, goto `write_with_feedback`. `LLMOutputError` → `validator_empty` question (stage 5, `details={"draft": final_article, "feedback": feedback}`) → `validator_gate`.
  - `async def write_with_feedback(state, runtime) -> dict | Command` — combines `feedback` and `human_feedback` (human first, labelled "Editor feedback:" / "Reviewer feedback:"); invariant raise if both empty; returns `{"final_article": text, "feedback": "", "human_feedback": ""}`; `LLMOutputError` → `empty_output` → `validator_gate` (`retry_node="write_with_feedback"`).
  - `def validator_start(state) -> str` — `"write_with_feedback"` if `human_feedback` else `"validator"`.
  - `def validator_gate_handlers()`: `validator_empty` (`RETRY_NO_THINKING` → `validator` with `thinking_off_once=True`; `OVERRIDE` → `write_with_feedback` with `human_feedback=text`; `FINISH` → `END`), `empty_output` as in the writer.

- [ ] **Step 1: Write failing tests**

```python
async def test_analyser_plan_goes_to_approval():
    cmd = await analyser(state(docs=[doc]), rt(llm=FakeLLM({"analyser": [ok(parsed=ArticlePlan(has_enough_material=True, plan="P"))]})))
    assert cmd.goto == "writer_gate" and cmd.update["pending"]["kind"] == "plan_approval"
    assert cmd.update["pending"]["details"]["plan"] == "P" and cmd.update["plan_draft"] == 1
async def test_analyser_revises_with_feedback(): ...  # plan_feedback "shorter" appears in the prompt FakeLLM recorded
async def test_analyser_questions_go_to_deep_research(): ...  # research_round 1, limit 3 → goto deep_researcher
async def test_analyser_stops_researching_at_round_limit():
    cmd = await analyser(state(docs=[doc], research_round=3), rt(llm=FakeLLM({"analyser": [ok(parsed=ArticlePlan(has_enough_material=False, questions=["q"]))]})))
    assert cmd.goto == END and cmd.update["additional_questions"] == ["q"]
async def test_analyser_force_plan_prompt(): ...  # force_plan=True → "Questions are not allowed" in prompt
async def test_analyser_empty_output_asks(): ...  # pending.kind == "empty_output", retry_node == "analyser"
async def test_thinking_off_once_respected(): ...  # FakeLLM records thinking=False, update resets flag
async def test_deep_researcher_increments_round(): ...  # {"research_round": 2}
async def test_write_uses_company_tone(): ...  # fake ToneLibrary sample recorded with "streameye"; prompt contains format_tone_samples(...) output
async def test_validator_pass_ends(): ...
async def test_validator_max_cycles_keeps_last_feedback():
    cmd = await validator(vstate(feedback_cycles=2), rt(llm=FakeLLM({"validator": [ok("- fix link")]})))
    assert cmd.goto == END and cmd.update["reached_max_feedbacks"] and cmd.update["last_validator_feedback"] == "- fix link"
async def test_validator_empty_asks_human(): ...  # kind "validator_empty", details.draft present
async def test_write_with_feedback_merges_human_first(): ...  # prompt has "Editor feedback:" before "Reviewer feedback:"
def test_validator_start(): assert validator_start({"human_feedback": "x"}) == "write_with_feedback"
```

- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement both modules.**
- [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit** — `feat(graph): writer and validator nodes with plan approval`

---

### Task 13: Main graph, appraiser, finished, Postgres checkpointer

**Files:**
- Create: `backend/src/blog_agent/graph/nodes/main.py`, `backend/src/blog_agent/graph/build.py`, `backend/src/blog_agent/persistence.py`
- Test: `backend/tests/graph/test_build.py`, `backend/tests/test_persistence.py`

**Interfaces:**
- Consumes: Tasks 9–12.
- Produces (`main.py`):
  - `async def appraiser(state, runtime) -> Command` — `final_article` → `graph_validator`; else `research_round >= research_limit` → `max_cycles` question (stage 1, `details={"rounds": research_round, "questions": additional_questions}`) → `main_gate`; else questions → `start_research` with `research_round + 1`; else invariant raise `ValueError("No article and no additional queries")`.
  - `async def finished(state) -> Command` → `main_gate` with `question("finished", 6, "The article is completed. Tell me what to change and I'll revise it.", [], details={"reached_max_feedbacks", "last_validator_feedback"})`.
  - `def main_gate_handlers() -> dict[GateKind, Handler]`: `no_queries_handlers()`, `search_failure_handlers("tavily_searcher", in_subgraph=False)`, `max_cycles` (`WRITE_ANYWAY` → `writer_graph` with `force_plan=True`; `ONE_MORE_ROUND` → `start_research` with `max_cycles_bonus + 1, research_round + 1`; `CHANGE_TOPIC`), `empty_output` (retry / retry without thinking on `retry_node`), `finished` (`FEEDBACK` → `graph_validator` with `human_feedback=text, feedback_cycles=0, reached_max_feedbacks=False`).
- Produces (`build.py`): `def build_graph(checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph` with `context_schema=RunContext`.
  - Writer subgraph (`WriterState`): `START → analyser`; nodes `analyser, writer_gate, deep_researcher, additional_search, write_check, write`; edges `deep_researcher → additional_search`, `write → END`; others route by `Command`.
  - Validator subgraph (`ValidatorState`): conditional `START → validator_start`; nodes `validator, write_with_feedback, validator_gate`; edge `write_with_feedback → validator`.
  - Main (`ResearcherState`): `START → start_research`; `add_conditional_edges("start_research", start_query_search, ["series_queries"])`; `series_queries → query_select`; nodes `query_select, tavily_searcher, writer_graph, appraiser, graph_validator, finished, main_gate`; edges `writer_graph → appraiser`, `graph_validator → finished`. Node names exactly as written here (the stage mapping in Task 14 and Plan 2 depend on them).
- Produces (`persistence.py`): `@asynccontextmanager async def open_checkpointer(database_url: str) -> AsyncIterator[AsyncPostgresSaver]` (calls `setup()` once).

- [ ] **Step 1: Write failing end-to-end tests** (`InMemorySaver`, all fakes; a `script()` helper builds a `FakeLLM` for a full happy path: 3× query_gen, query_select, analyser plan, analyser write verdict, writer article, validator `_PASS_`)

```python
async def test_happy_path_pauses_for_plan_then_finishes():
    g = build_graph(InMemorySaver()); cfg = {"configurable": {"thread_id": "t1"}}
    out = await g.ainvoke({"user_topic": "AI video", "company": "streameye"}, cfg, context=ctx)
    assert out["__interrupt__"][0].value["kind"] == "plan_approval"
    out = await g.ainvoke(Command(resume={"option": "approve"}), cfg, context=ctx)
    assert out["__interrupt__"][0].value["kind"] == "finished"
    assert out["final_article"] == "ARTICLE"

async def test_human_feedback_pass_resets_cycles():
    ...  # after "finished", resume {"text": "make it shorter"} → write_with_feedback called with "make it shorter",
    ...  # validator runs again, ends at "finished"; state feedback_cycles reset to 0 before the pass
async def test_change_topic_restarts_research(): ...  # below-cutoff search → resume {"option":"change_topic","text":"new"} → series_queries got "new"
async def test_write_anyway_forces_plan(): ...  # rounds exhausted → max_cycles → write_anyway → analyser prompt contains "Questions are not allowed"
async def test_cancel_raises_run_cancelled(): ...
async def test_history_not_duplicated_across_subgraphs():
    ...  # reply to plan approval with text feedback, then approve → chat_history has exactly 2 turns at "finished"
async def test_invariant_failure_then_retry_from_checkpoint():
    ...  # fake search raises ValueError once (invariant) → ainvoke raises; then ainvoke(None, cfg) continues to plan_approval

@pytest.mark.pg
async def test_resume_from_postgres_in_new_graph():
    async with open_checkpointer(TEST_DB) as saver:
        out = await build_graph(saver).ainvoke(inp, cfg, context=ctx)
    assert out["__interrupt__"][0].value["kind"] == "plan_approval"
    async with open_checkpointer(TEST_DB) as saver2:          # fresh saver + graph = "after restart"
        out = await build_graph(saver2).ainvoke(Command(resume={"option": "approve"}), cfg, context=ctx2)
    assert out["__interrupt__"][0].value["kind"] == "finished"
```

- [ ] **Step 2: Run — FAIL.** `uv run pytest tests/graph/test_build.py -v` (and with `TEST_DATABASE_URL` set for the pg test)
- [ ] **Step 3: Implement `main.py`, `build.py`, `persistence.py`.**
- [ ] **Step 4: Run — PASS** (whole suite: `uv run pytest -v`).
- [ ] **Step 5: Commit** — `feat(graph): main graph wiring, appraiser, finished gate, Postgres checkpointer`

---

### Task 14: Stage mapping and terminal CLI

**Files:**
- Create: `backend/src/blog_agent/runs/__init__.py`, `backend/src/blog_agent/runs/stages.py`, `backend/src/blog_agent/factory.py`, `backend/src/blog_agent/cli.py`
- Test: `backend/tests/runs/test_stages.py`, `backend/tests/test_cli.py`, `backend/tests/test_live.py`

**Interfaces:**
- Produces (`stages.py`): `STAGES: tuple[str, ...] = ("Researching topic", "Approve plan", "Writing the article", "Feeding back (agent)", "Feedback by agent", "Finished article")`; `def stage_for_node(node: str) -> int | None` (`start_research, series_queries, query_select, tavily_searcher, deep_researcher, additional_search, analyser` → 1; `write_check, write` → 3; `validator, write_with_feedback` → 4; `finished` → 6; gates and `appraiser` → `None`, i.e. keep the current stage); `def stage_for_question(q: PendingQuestion) -> int` = `q["stage"]`.
- Produces (`factory.py`): `def build_context(settings: EnvSettings, params: RunParams, choice: ModelChoice) -> RunContext` wiring `LLMClient(load_models(settings.models_file), choice)`, `TavilySearch`, `CrawlFarmFetcher`, `ToneLibrary`, `date.today()`. Plan 2 reuses it.
- Produces (`cli.py`): `main()` with subcommands
  - `blog-agent run --topic TEXT --company NAME [--thread ID] [--thinking-model ID] [--fast-model ID]` (models default to `default_choice(...)`: the first local model listed for each slot), and
  - `blog-agent resume --thread ID`.
  Both stream with `graph.astream(..., stream_mode=["updates", "custom"], subgraphs=True)` against `open_checkpointer(settings.database_url)`, print `[stage n/6] <name>` when the stage changes, print custom events (`sources_found`, `research_round`, `llm_retry`, `validator_cycle`), and at an interrupt print the message, the `details` that matter (plan Markdown, best results, draft) and numbered options, then read one line: a number picks that option (asking for text when `needs_text`), anything else is sent as `{"text": line}`. `RunCancelled` prints "Cancelled." and exits 0; other exceptions print `Failed at stage n: <error>` and the resume command, exit 1. At `finished`, an empty line exits and prints where the article was saved: `./articles/<thread>.md` (CLI only; git-ignored).
- Modify: `.gitignore` (add `articles/`).

- [ ] **Step 1: Write failing tests**

```python
def test_stage_for_node():
    assert stage_for_node("additional_search") == 1 and stage_for_node("write") == 3
    assert stage_for_node("write_with_feedback") == 4 and stage_for_node("main_gate") is None

def test_cli_answer_parsing():
    opts = NO_RELEVANT_OPTIONS
    assert parse_answer("2", opts) == {"option": opts[1]["id"]}
    assert parse_answer("make it shorter", opts) == {"text": "make it shorter"}

@pytest.mark.live
async def test_live_smoke():
    ...  # real .env: run "latest open-source video codecs" for streameye up to plan_approval; assert plan non-empty
```
(`parse_answer(line: str, options: list[Option]) -> HumanReply` lives in `cli.py`.)

- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement** `stages.py`, `factory.py`, `cli.py`.
- [ ] **Step 4: Run — PASS** (`uv run pytest -v`; then `uv run pytest -m live -v` with a real `.env`, the model server reachable, and Postgres up).
- [ ] **Step 5: Manual acceptance on the Mac** — `uv run blog-agent run --topic "<a real topic>" --company streameye`: see stage lines, approve or give feedback on the plan, reach "finished", send one round of feedback, get the revised article in `articles/<thread>.md`. Kill the process at plan approval and `uv run blog-agent resume --thread <id>` continues.
- [ ] **Step 6: Commit** — `feat: stage mapping, context factory and terminal CLI`
