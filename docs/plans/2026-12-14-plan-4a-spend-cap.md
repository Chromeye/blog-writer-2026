# Plan 4a — Monthly spend cap: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refuse requests that would start or resume a paid-model article once the month's recorded LLM spend reaches `MONTHLY_SPEND_CAP_USD`, and show the budget in the UI.

**Architecture:**
- A small `runs/budget.py` reads the month's spend (via `Repo.usage_for_month`) and decides whether a call is refused.
- `RunManager.reply` / `retry` and the create endpoint call it before writing anything; a refusal is a 409 with a string `detail`.
- `GET /api/budget` feeds a banner in the shell, a Settings row, and the disabled states of Start and the reply controls.

**Tech Stack:** FastAPI, pydantic-settings, psycopg (backend, pytest); Next.js, TanStack Query, Vitest + Testing Library (frontend).

**Spec:** `docs/plans/2026-12-14-spend-cap-design.md` (approved 2026-12-14). Read it first.

## Global Constraints

- The cap comes only from `.env` (`MONTHLY_SPEND_CAP_USD`). No API or UI can change it.
- Unset or empty means no cap; `0` refuses every paid call; negative or non-numeric fails startup.
- Month = calendar month in UTC, the same window as `GET /api/usage` (`Repo.usage_for_month`).
- Spent = sum of `llm_calls.cost_usd` for the month. Tavily isn't counted.
- Reached = `cap is not None and spent >= cap`. Warning = `spent >= 0.8 * cap` and not reached.
- Paid article = either of its models (`thinking_model`, `fast_model`) is an entry in `models.json` with `local: false`. A model id missing from `models.json` counts as not paid; the existing model check refuses it elsewhere.
- Refused at the cap, for a paid article only:
  - `POST /api/articles` (before the row is created).
  - `POST .../reply` with any option except `cancel`.
  - `POST .../retry`.
- Never refused: reply `cancel`, `revert`, `cancel`, `DELETE`, every GET, SSE, `PUT /api/settings`.
- Already running or queued runs are never stopped.
- Refusal = HTTP 409, string `detail`, exact copy: `Monthly budget reached ($50.12 of $50.00). Articles using only local models still work.` (amounts with 2 decimals). A refused reply isn't saved to the chat, and the pending question stays.
- UI copy, exact:
  - Warning banner: `80% of this month's budget used ($41.30 of $50.00).`
  - Reached banner: `Monthly budget reached. Articles using cloud models are paused until next month; local-model articles still work.`
  - Blocked control note: `Monthly budget reached. Articles using only local models still work.`
  - Settings row:
    - with a cap: `$41.30 of $50.00 this month`, plus `Set by the administrator (MONTHLY_SPEND_CAP_USD)`.
    - with no cap: `No monthly cap set`.
- Tests: backend `uv run pytest -m "not live"` (never bare `-m pg`); frontend `pnpm test`, `pnpm typecheck`, `pnpm lint`.
- Public repo: no hostnames, IPs or office details in code, docs or commits.

## Review Focus

1. **Reply `cancel` at the cap:** it must still go through, for a paid article too. The test is in Task 3.
2. **Local-only article at the cap:** a reply, retry or create with both models local must work. The tests are in Tasks 3 and 4.
3. **Empty `MONTHLY_SPEND_CAP_USD=` in `.env`:** it means no cap, not a startup error. `.env.example` ships it empty. The test is in Task 1.
4. **Spend from last month:** it must not count. This relies on `usage_for_month`'s existing window; the test is in Task 2.
5. **Refused reply:** no chat message, no status change, `pending_interrupt` unchanged. Otherwise the UI would show an answer the agent never got. The test is in Task 3.

---

### Task 1: The cap setting

**Files:**
- Modify: `backend/src/blog_agent/config.py`
- Modify: `.env.example`
- Test: `backend/tests/test_config.py`

**Interfaces:**
- Produces: `EnvSettings.monthly_spend_cap_usd: float | None` (default `None`, `ge=0`).

- [ ] **Step 1: Write the failing tests** in `test_config.py`. Follow the pattern of `test_max_concurrent_runs_must_be_positive`:
  - `test_spend_cap_defaults_to_none`: unset → `None`.
  - `test_spend_cap_empty_means_none`: `MONTHLY_SPEND_CAP_USD=""` → `None`.
  - `test_spend_cap_reads_a_number`: `"50"` → `50.0`; `"0"` → `0.0`.
  - `test_spend_cap_rejects_negative_and_text`: `"-1"` and `"lots"` raise `ValidationError`.
- [ ] **Step 2: Run** `uv run pytest tests/test_config.py -v`. Expected: the four new tests FAIL.
- [ ] **Step 3: Implement** the field in `EnvSettings`.
  - Add a `field_validator("monthly_spend_cap_usd", mode="before")` that turns `""` into `None`. pydantic-settings otherwise rejects an empty value for `float | None` (checked).
  - Add to `.env.example`, after `MAX_CONCURRENT_RUNS`, with the empty value:

    ```
    # Monthly spend cap in USD for paid (cloud) models. Empty: no cap. 0: paid models always refused.
    MONTHLY_SPEND_CAP_USD=
    ```
- [ ] **Step 4: Run** `uv run pytest tests/test_config.py -v`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: MONTHLY_SPEND_CAP_USD setting`.

### Task 2: The budget module

**Files:**
- Create: `backend/src/blog_agent/runs/budget.py`
- Test: `backend/tests/runs/test_budget.py`

**Interfaces:**
- Consumes: `Repo.usage_for_month(year, month) -> list[ModelUsage]` (each has `.cost_usd`) and `ModelEntry.local`.
- Produces:
  - `WARN_AT: float = 0.8`
  - `BudgetState = Literal["none", "ok", "warning", "reached"]`
  - `@dataclass(frozen=True) class Budget`:
    - fields: `month: str` (`"YYYY-MM"`), `spent_usd: float`, `cap_usd: float | None`
    - property `state -> BudgetState`
  - `def is_paid(models: Mapping[str, ModelEntry], model_ids: Iterable[str]) -> bool`
  - `async def read_budget(repo: Repo, cap: float | None, now: datetime | None = None) -> Budget` (`now` defaults to `datetime.now(UTC)`)
  - `def reached_message(b: Budget) -> str` (the exact 409 copy)
  - `async def paid_call_refusal(repo: Repo, models: Mapping[str, ModelEntry], cap: float | None, model_ids: Iterable[str]) -> str | None`:
    - `None` when allowed.
    - Otherwise the message.
    - It doesn't touch the database when `cap is None` or the ids aren't paid.

  This returns a string instead of raising, so `budget.py` doesn't import `runs/manager.py` (manager imports budget).

- [ ] **Step 1: Write the failing tests.**
  - Pure:
    - `test_state`: cap `None` → `"none"`; `(39.99, 50)` → `"ok"`; `(40, 50)` → `"warning"`; `(50, 50)` → `"reached"`; `(0, 0)` → `"reached"`.
    - `test_is_paid`: with `ep("cloud")` and `ep("loc", local=True, price_in_per_mtok=None, price_out_per_mtok=None)` from `tests/fakes.py`:
      - `["loc", "loc"]` → False; `["loc", "cloud"]` → True; `["gone"]` → False.
    - `test_reached_message`: `Budget("2026-12", 50.123, 50.0)` → `"Monthly budget reached ($50.12 of $50.00). Articles using only local models still work."`
  - `pg`, on the `pool` fixture and `Repo`; create an article, then use `repo.add_llm_call(...)`:
    - `test_read_budget_sums_this_month`: two calls of 10.0 and 5.5 → `spent_usd == 15.5`; `month` is the current UTC `YYYY-MM`.
    - `test_read_budget_ignores_last_month`: one call, then `UPDATE llm_calls SET created_at = created_at - interval '40 days'` → `spent_usd == 0.0`.
    - `test_paid_call_refusal`:
      - Cap 10, spent 10, paid ids → the message.
      - Local ids → `None`.
      - Cap `None` → `None`.
      - Spent 9.99 → `None`.
- [ ] **Step 2: Run** `uv run pytest tests/runs/test_budget.py -m "not live" -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `budget.py` with the interfaces above. `read_budget` sums `cost_usd` over `usage_for_month` rows.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: budget module (month spend, paid models, refusal message)`.

### Task 3: RunManager refuses paid replies and retries at the cap

**Files:**
- Modify: `backend/src/blog_agent/runs/manager.py` (`RunManager.__init__`, `reply`, `retry`)
- Modify: `backend/tests/conftest.py` (`make_manager` gains `spend_cap=None`, passed through)
- Test: `backend/tests/runs/test_manager.py`

**Interfaces:**
- Consumes: `budget.paid_call_refusal` (Task 2).
- Produces:
  - A new keyword-only constructor parameter `RunManager(..., max_concurrent, *, spend_cap: float | None = None)`.
  - A property `RunManager.spend_cap -> float | None`, used by the API in Task 4.

- [ ] **Step 1: Write the failing tests** (`pg`). Use the existing helpers `at_plan_approval`, `completed_article`, `at_no_queries`, `finish`. Run spend up with `repo.add_llm_call(article_id, "writer", "think-a", 1, 1, 60.0)` against `spend_cap=50`.
  - `test_reply_refused_at_cap_for_paid_article`:
    - At plan approval, `reply(..., {"option": "approve"})` raises `Conflict` whose text equals `reached_message(...)`.
    - Then the row's `status`, `pending_interrupt` and the chat message count are unchanged.
  - `test_feedback_and_agent_review_refused_at_cap`: on a completed article, typed text and `{"option": "agent_review"}` both raise `Conflict`.
  - `test_reply_cancel_allowed_at_cap`: at `no_queries`, `{"option": "cancel"}` works, and the article ends `cancelled`.
  - `test_retry_refused_at_cap`: a failed article (as in `test_invariant_failure_marks_failed`) → `retry` raises `Conflict`, and the status stays `failed`.
  - `test_local_article_not_refused_at_cap`: models both `local=True` without prices → the approve reply goes through.
  - `test_running_article_not_stopped_at_cap`: spend passes the cap while a run is in progress; the run still reaches `needs_input`.
  - `test_no_cap_never_refuses`: `spend_cap=None`, spent 1000 → the reply goes through.
- [ ] **Step 2: Run** `uv run pytest tests/runs/test_manager.py -m "not live" -k "cap" -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - In `reply`: after `_check_reply` and the finished-cancel check, before `_say`, when `option != CANCEL`, call `paid_call_refusal(self._repo, self._models, self._spend_cap, (article.thinking_model, article.fast_model))`. If a message comes back, raise `Conflict(message)`.
  - In `retry`: the same check after the `status != "failed"` check, before `aget_state`.
- [ ] **Step 4: Run** `uv run pytest tests/runs -m "not live" -v`. Expected: PASS, with no other test broken.
- [ ] **Step 5: Commit**: `feat: refuse paid replies and retries once the monthly cap is reached`.

### Task 4: API — refuse creation at the cap, `GET /api/budget`

**Files:**
- Modify: `backend/src/blog_agent/api/deps.py`: pass `spend_cap=env.monthly_spend_cap_usd` to `RunManager`.
- Modify: `backend/src/blog_agent/api/articles.py` (`create_article`)
- Modify: `backend/src/blog_agent/api/meta.py`: new `BudgetReport` model and route.
- Modify: `backend/tests/api/conftest.py`: `make_deps(..., spend_cap=None)` forwards it to `make_manager`.
- Modify: `docs/api.md`: the endpoint, plus the budget 409 on create, reply and retry.
- Regenerate: `frontend/openapi.json`, `frontend/src/api/schema.d.ts` (`cd frontend && pnpm gen:api`).
- Test: `backend/tests/api/test_meta_api.py`, `backend/tests/api/test_articles_api.py`

**Interfaces:**
- Consumes: `RunManager.spend_cap` (Task 3); `read_budget`, `paid_call_refusal`, `Budget.state` (Task 2).
- Produces: `GET /api/budget` → `BudgetReport {month: str, spent_usd: float, cap_usd: float | None, state: "none" | "ok" | "warning" | "reached"}`. This is the TS type `components["schemas"]["BudgetReport"]`, used by Tasks 5 and 6.

- [ ] **Step 1: Write the failing tests.**
  - `test_budget_states` (meta):
    - No cap → `state == "none"`, `cap_usd is None`.
    - Cap 50 with 41.30 spent → `"warning"` and `spent_usd == 41.3`.
    - 50 spent → `"reached"`.
    - 10 spent → `"ok"`.
  - `test_create_refused_at_cap` (articles):
    - With paid models at the cap, `POST /api/articles` → 409, and `detail` is the exact message.
    - The article list stays empty.
  - `test_create_allowed_at_cap_with_local_models`: same with both Settings models local → 201.
  - `test_reply_and_retry_409_at_cap`: from `at_plan`, raise spend, then a reply with `approve` → 409 with a string `detail`.
  - `test_budget_is_in_the_openapi_schema`: as `test_revert_is_in_the_openapi_schema`.
- [ ] **Step 2: Run** `uv run pytest tests/api -m "not live" -k "budget or cap" -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `create_article`: after `check_models` and before `create_article`, check with `(settings.thinking_model, settings.fast_model)`. A refusal raises `HTTPException(409, detail=message)`.
  - Route: `@router.get("/budget", response_model=BudgetReport)` returns `read_budget(deps.repo, deps.manager.spend_cap)` as the model.
  - Regenerate the client. Add a `BudgetReport` alias to `frontend/src/api/types.ts`, next to the other schema aliases.
- [ ] **Step 4: Run** `uv run pytest -m "not live"`, then `cd ../frontend && pnpm typecheck`. Expected: all PASS.
- [ ] **Step 5: Commit**: `feat(api): budget endpoint; refuse paid article creation at the cap`.

### Task 5: UI — budget banner and Settings row

**Files:**
- Modify: `frontend/src/api/queries.ts`:
  - Add `keys.budget = ["budget"]` and `useBudget()` (`refetchInterval: 15000`).
  - `writeArticle` also invalidates `["budget"]`.
- Create: `frontend/src/lib/budget.ts`
- Create: `frontend/src/components/BudgetBanner.tsx` (client component)
- Modify: `frontend/src/components/article/sections/Banner.tsx`: new tone `alert: "border-action-tint-border bg-action-tint text-action-tint-text"`. There are no error tokens; DESIGN.md's action tint is the red family.
- Modify: `frontend/src/components/Shell.tsx`: `<BudgetBanner />` at the top of `<main>`, above `children`.
- Modify: `frontend/src/components/Shell.test.tsx`: `vi.mock("./BudgetBanner", () => ({ BudgetBanner: () => null }))`.
- Create: `frontend/src/components/settings/BudgetRow.tsx`, rendered in `src/app/settings/page.tsx` above `<UsageReport />`.
- Modify: `frontend/src/test/meta.ts`: `metaResponse` answers `/api/budget` with `{month: "2026-12", spent_usd: 0, cap_usd: null, state: "none"}` by default.
- Modify: `docs/design/DESIGN.md`: the banner states and the Settings row.
- Test: `frontend/src/lib/budget.test.ts`, `frontend/src/components/BudgetBanner.test.tsx`, `frontend/src/components/settings/BudgetRow.test.tsx`

**Interfaces:**
- Consumes: `BudgetReport` (Task 4); `ModelInfo.local`.
- Produces, in `lib/budget.ts`:
  - `isPaid(models: ModelInfo[] | undefined, ids: string[]): boolean`. It's `false` while models are loading, so nothing is locked by mistake; the server still refuses.
  - `budgetBlocks(budget: BudgetReport | undefined, models: ModelInfo[] | undefined, ids: string[]): boolean` = `budget?.state === "reached" && isPaid(models, ids)`.
  - `BLOCKED_NOTE`: the exact blocked-control copy.
  - `formatUsd(n: number): string` → `"$41.30"`. Reuse the format helper in `lib/format.ts` if one exists.

- [ ] **Step 1: Write the failing tests.**
  - `budget.test.ts`:
    - `isPaid` with `testModels`: `["fast"]` → false; `["thinking", "fast"]` → true; `undefined` models → false.
    - `budgetBlocks` is false for `"warning"` and true for `"reached"` with paid ids.
  - `BudgetBanner.test.tsx`:
    - `"none"` and `"ok"` render nothing.
    - `"warning"` renders the exact warning copy with amounts.
    - `"reached"` renders the exact reached copy, and the element has `role="status"`.
  - `BudgetRow.test.tsx`: the cap and no-cap copy, exact.
- [ ] **Step 2: Run** `pnpm test src/lib/budget.test.ts src/components/BudgetBanner.test.tsx src/components/settings/BudgetRow.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement.** Use `Banner tone="warning"` for warning and `tone="alert"` for reached.
- [ ] **Step 4: Run** `pnpm test && pnpm typecheck && pnpm lint`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(ui): monthly budget banner and Settings row`.

### Task 6: UI — lock Start and the reply controls for paid articles at the cap

**Files:**
- Modify: `frontend/src/components/article/ArticleForm.tsx` (`NewForm`)
- Modify: `frontend/src/components/chat/ChatBubble.tsx`: `OptionButtons` prop `disabled: boolean` becomes `isDisabled: (id: string) => boolean`; update every caller.
- Modify: `frontend/src/components/chat/ChatPanel.tsx`
- Modify: `frontend/src/components/ArticleActions.tsx` (Retry)
- Create: `frontend/src/hooks/useBudgetBlocked.ts`
- Test: `ArticleForm.test.tsx`, `ChatPanel.test.tsx`, a new `ArticleActions.test.tsx`

**Interfaces:**
- Consumes: `useBudget`, `useModels`, `useSettings`, `budgetBlocks`, `BLOCKED_NOTE` (Task 5).
- Produces: `useBudgetBlocked(ids: string[]): boolean` (combines `useBudget` + `useModels` + `budgetBlocks`).

- [ ] **Step 1: Write the failing tests.** The fetch mocks answer `/api/budget` with `state: "reached"`. Use `testModels`: `thinking` is paid, `fast` is local.
  - `ArticleForm`:
    - Settings models `thinking`/`fast` → the submit button is disabled and `BLOCKED_NOTE` is shown.
    - Settings models `fast`/`fast` → enabled.
  - `ChatPanel`, article with models `thinking`/`fast` at a `no_queries` question:
    - Retry and Change topic are disabled; Cancel is enabled.
    - The reply box is disabled; `BLOCKED_NOTE` is shown.
    - With `state: "warning"` everything is enabled.
  - `ArticleActions`: a failed paid article → Retry disabled; Delete enabled.
- [ ] **Step 2: Run** `pnpm test src/components/article/ArticleForm.test.tsx src/components/chat/ChatPanel.test.tsx src/components/ArticleActions.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `NewForm`: add `&& !blocked` to `canSubmit`, where `blocked = useBudgetBlocked([settings.thinking_model, settings.fast_model])`; show `BLOCKED_NOTE` next to the button.
  - `ChatPanel`: `blocked = useBudgetBlocked([article.thinking_model, article.fast_model])`.
    - `ReplyBox disabled={!can || blocked}`.
    - `OptionButtons isDisabled={(id) => inFlight || !can || (blocked && id !== "cancel")}`.
    - Show `BLOCKED_NOTE` above the reply box when `blocked`.
  - `ArticleActions`: Retry `disabled={!a.retry || blocked}`.
  - `actions()` in `lib/status.ts` stays unchanged: budget is not row state.
- [ ] **Step 4: Run** `pnpm test && pnpm typecheck && pnpm lint`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(ui): lock paid-article actions at the monthly cap`.

### Task 7: Docs and final check

**Files:**
- Modify: `CLAUDE.md`:
  - Status: Plan 4a built.
  - Build notes: the cap, its 409, `GET /api/budget`, and that the `OptionButtons` prop is now `isDisabled`.
- Modify: `README.md`: one line on `MONTHLY_SPEND_CAP_USD` where the env vars are described.

- [ ] **Step 1: Run** the full checks:
  - `cd backend && uv run pytest -m "not live"`
  - `cd frontend && pnpm test && pnpm typecheck && pnpm lint`

  Expected: all PASS. Record the counts in `CLAUDE.md`.
- [ ] **Step 2: Manual check on the dev stack.**
  - Set `MONTHLY_SPEND_CAP_USD=0` in `.env` and restart the api.
  - Settings with a cloud model → Start disabled with the note, and the red banner shows.
  - Switch both Settings models to local → Start works.
  - Restore `.env`.
- [ ] **Step 3: Commit**: `docs: record Plan 4a (monthly spend cap)`.
