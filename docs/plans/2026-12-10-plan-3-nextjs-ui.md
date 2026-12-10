# Plan 3 · Next.js UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 1 web UI (Home, New Article in all its states, Article View, Settings) on top of the Plan 2 API, so a whole article can be started, steered, finished, edited and downloaded from the browser.

**Architecture:** A Next.js App Router app in `frontend/`. Layout, shell and `page.tsx` files are server components; the parts that fetch, stream or take input are client components that talk to FastAPI directly from the browser (`NEXT_PUBLIC_API_BASE` in dev, same origin `/api` in prod). No data is fetched on the Next server (Decision 11). REST goes through a typed `openapi-fetch` client generated from the backend's OpenAPI schema, cached with TanStack Query. One `EventSource` per open article feeds a pure reducer that patches the query cache. All rules about which buttons an article allows live in two pure modules (`lib/status.ts`, `lib/options.ts`), so the components stay thin and the rules are unit-tested in one place.

**Tech Stack:** Next.js (current stable, App Router, TypeScript strict, `output: "standalone"`), React, Tailwind CSS v4 (tokens in `@theme`), TanStack Query v5, `openapi-typescript` + `openapi-fetch`, `react-markdown` + `remark-gfm`, `@radix-ui/react-popover` (confirm popovers), `next/font/google` (Space Grotesk, Source Sans 3). Tests: Vitest + jsdom + React Testing Library + `@testing-library/user-event`. Package manager: **pnpm** (`pnpm-lock.yaml` committed; `packageManager` field in `package.json`). Pin current stable versions at build time.

**Spec:** `docs/design/DESIGN.md` (tokens, screens, states, copy), `docs/design/mockups/*.dc.html` (markup, spacing, copy reference; not runnable), technical design `docs/plans/2026-12-07-technical-design.md` §11, `docs/api.md` (endpoints, events, error shapes), `CLAUDE.md` "Phase 1 decisions" and **"Build notes for Plan 3"** (the UI rules). Visual source of truth: the live canvas linked in DESIGN.md.

### Plan series
1. ~~Graph package + CLI~~ (built 2026-12-08).
2. ~~API, app tables, run manager, SSE~~ (built 2026-12-09/10).
3. **This plan:** Next.js UI.
4. Deployment: `api` and `web` in compose, `--profile local` with Caddy, office profile, the Caddy `/api/*` origin question (CLAUDE.md Plan 3 notes).

### Decisions taken in this plan (approved by the owner 2026-12-10)
1. **The UI never sends `{"option": "cancel"}`.** Every Cancel goes through `POST .../cancel`, which works at any pending question (Plan 2 change 7a) and avoids the 422 where Cancel isn't offered. `cancel` is therefore filtered out of the option buttons and shown as one **Cancel article** button by the rules in `lib/status.ts`.
2. **The question payload is typed in the backend, not by hand.** Today `Article.pending_interrupt`, `ChatMessage.options` and `Article.sources` are untyped `dict`s in the API models, so OpenAPI says "any object" and the generated TS types say nothing. Task 2 changes the API models to use the existing TypedDicts (`PendingQuestion`, `Option` from `graph/state.py`, plus a new `Source {title, url, score}`); no runtime change, only the schema. The generated client then knows `kind`, `options[].id`, `needs_text` etc., and the stale-schema test catches drift. Only `details` stays a loose dict (each gate builds its own); `src/api/types.ts` adds a small per-kind `details` type, narrowed by `kind`.
3. **OpenAPI schema is committed** as `frontend/openapi.json`, dumped from `create_app().openapi()` without a database, with a backend test that fails when it is stale. The frontend build needs no Python or running API.
4. **Home refreshes by polling** (`GET /articles` every 5 s while the tab is visible). Only an open article uses SSE; there is no list stream in the API.
5. **An option that needs text** (`change_topic`, `override`) is labelled with a trailing "…" and arms the reply box instead of sending: the button stays pressed, a chip with the option's label and a "×" (disarm) appears above the box, the placeholder changes to that option's prompt, and Send posts `{option, text}`. Mockup: artboard "Chat · where the option buttons appear" in https://claude.ai/artifact/Q4bTycMwZPenBUjWGqQCAR#artboard-ChatStates.
6. **Lost reply note:** a `failed` article whose last chat message is from the user shows "Your last reply was not applied. Retry will ask the question again." (CLAUDE.md "Lost reply").
7. **Spend:** the article shows `cost_usd` and token counts; the list shows cost only when above 0; the month report from `GET /api/usage` is a section at the bottom of Settings (DESIGN.md has no screen for it).
8. **Header and cover images** are placeholder blocks (DESIGN.md: "to be filled with the user's image"). Swapping in real images is a follow-up, not this plan.
9. **Destructive actions confirm in a popover** anchored to the button (no `window.confirm`): Delete, Cancel article, Keep previous version, Reset to defaults. `<ConfirmButton label confirmText confirmLabel onConfirm>` (Radix Popover: focus moves into it, Esc and outside click close it, focus returns to the button). The popover holds one sentence and two buttons, e.g. "Delete this article for everyone?" **Delete** / **Keep**.
10. **No Playwright.** Component tests with a fake `fetch` and a fake `EventSource` cover the flows; the last task is a manual run-through against the real backend.
11. **Server components where they cost nothing.** `layout.tsx`, `Shell` and every `page.tsx` are server components (a page awaits `params` and renders e.g. `<ArticleScreen id={id} />`); only the active nav link (`usePathname`) and the data-driven parts are `"use client"`. No server-side data fetching: every screen is live (SSE, polling, buttons), the data would be stale at once, and fetching on the Next server needs a second API address (the internal one) plus hydrating TanStack Query, for no gain on a LAN app with a handful of users. Revisit if Plan 4 proxies `/api/*` through Next.
12. **Chat answers, the action bar controls.** Answers to the agent's question (option buttons, free text) live only in the chat. Everything that acts on the article as a whole (Retry, Cancel article, Keep previous version, Delete, Download, Edit article) lives in one action bar: the Progress Panel header, the Article View top bar, the Home row. This moves **Cancel article** out of the chat (the `NewArticle-Plan` mockup drew it there), so it is in the same place in every state. See "Screen states and controls".
13. **Article details (mockup approved by the owner 2026-12-10).** A Details tab next to the edit chat in Article View and compact live facts in the Progress Panel: https://claude.ai/artifact/Q4bTycMwZPenBUjWGqQCAR. Task 11a.

## Screen states and controls

Two places take input (Decision 12):
- **Chat** (right column of the article screen, edit chat in Article View): the agent's question with its **option buttons** on the last agent message, and the **reply box**. Free text is accepted whenever a question is pending. The backend's reply router (fast model) maps it to one of the offered options, or treats it as feedback where the question takes feedback (plan approval, finished article). If it can't map it, the agent asks again ("I need a bit more: …").
- **Action bar** (Progress Panel header / Article View top bar / Home row): article-level buttons. Destructive ones confirm in a popover (Decision 9).

An option marked *arms* needs text: clicking it sends nothing, the reply box placeholder changes to its prompt and a small "×" disarms it; Send posts `{option, text}` (Decision 5). Typing the same thing without clicking ("try AV1 royalties instead") works too, via the router.

| State (status · question kind) | Chat option buttons | Free text in the reply box means | Action bar |
|---|---|---|---|
| `queued` / `researching` / `writing` / `validating` | none; box disabled, hint "The agent is working. You can reply when it asks." | (disabled) | **Cancel article**; Delete disabled |
| `needs_input` · `plan_approval` | **Approve plan** (primary) | plan feedback → plan regenerated (Draft N+1) | Cancel article, Delete |
| `needs_input` · `no_queries` | **Change topic and retry** (primary, arms: "New topic…"), Retry | routed to an option; a new topic in the text → change topic | Cancel article, Delete |
| `needs_input` · `no_relevant_results` | **Change topic and retry** (arms), Retry, Lower the relevance cutoff and retry | routed | Cancel article, Delete |
| `needs_input` · `all_walled` | **Change topic and retry** (arms), Retry | routed | Cancel article, Delete |
| `needs_input` · `max_cycles` | **Write with what we have** (primary), One more research round, Change topic (arms) | routed | Cancel article, Delete |
| `needs_input` · `empty_output` | **Retry** (primary), Retry without thinking (hidden when `retry_node` is `write`/`write_with_feedback`) | routed | Cancel article (or Keep previous version if `completed_at`), Delete |
| `needs_input` · `validator_empty` | **Retry without thinking** (primary), Override (arms: "Your feedback for the writer…"), Finish the article as is | routed; feedback text → Override | Cancel article (or Keep previous version if `completed_at`), Delete |
| `completed` (question `finished`) | none | edit feedback → starts an edit pass (`editing`) | Download .md, Open in Article View / Edit article, Delete |
| `editing` (`completed_at` set) | none; box disabled, working hint | (disabled) | **Keep previous version**; Delete disabled |
| `needs_input` with `completed_at` (a gate during an edit pass) | as for its kind above | as above | **Keep previous version** (never Cancel), Delete |
| `failed`, no `completed_at` | none; box disabled; lost-reply note when it applies | (disabled) | **Retry from last checkpoint** (primary), Cancel article, Delete |
| `failed`, `completed_at` set | none; box disabled | (disabled) | **Keep previous version** (primary), Retry from last checkpoint, Delete |
| `cancelled` | none; chat read-only | (disabled) | Delete (+ Download .md if there is text) |

Any request in flight for this article disables every control above until the server's next `article` event (Global Constraints). The Progress Panel body (Task 8) only explains (banners, plan, draft, sources); it holds no buttons except "Open in Article View".

## Global Constraints

- All frontend code under `frontend/`; source in `frontend/src/`, tests next to the code as `*.test.ts(x)`. Run commands from `frontend/` with `pnpm …`.
- Every task ends green on: `pnpm typecheck`, `pnpm lint`, `pnpm test`. Backend tasks also: `cd backend && uv run pytest -q`.
- No IPs, hostnames, keys or office names in code, defaults, docs or commit messages (public repo). The only URL default is `http://localhost:8000` in `.env.development`.
- `NEXT_PUBLIC_API_BASE`: `http://localhost:8000` in dev (`frontend/.env.development`, committed), empty in prod so calls go to `/api` on the same origin. Never hard-code a host elsewhere.
- No Next API routes, route handlers or server actions, and no data fetching on the Next server. `layout.tsx`, `Shell` and `page.tsx` files are server components; `"use client"` only on components that use state, effects, browser APIs or TanStack Query (Decision 11).
- Fonts via `next/font/google` only (served locally after build; no runtime Google calls). No other external runtime requests.
- Tokens, type and shape exactly as DESIGN.md "Tokens" (hex values verbatim). `color.brand` `#FF5A36` is never used for text on white or as a background behind white text. Primary buttons use `color.action` `#D93D17`.
- Stage names verbatim from `backend/src/blog_agent/runs/stages.py` `STAGES`: `Researching topic`, `Approve plan`, `Writing the article`, `Feeding back (agent)`, `Feedback by agent`, `Finished article`.
- Statuses: `queued`, `researching`, `needs_input`, `writing`, `validating`, `completed`, `editing`, `failed`, `cancelled`. **Busy** (graph in motion) = `queued`, `researching`, `writing`, `validating`, `editing`.
- While busy, or while a request for this article is in flight: chat input, Send, option buttons, Retry and Delete are disabled. Only Cancel article (before `completed_at`), Keep previous version (after it) and reading stay available (owner note 2026-12-10).
- Chat messages are deduped by `id` and ordered by `id`. A new `snapshot` replaces article and messages.
- Error display: 422 → each `detail[].msg` on its own line; 404/409 → the string `detail`. A 409 also refetches the article.
- Accessibility (DESIGN.md): real `<button>`/`<a>`/`<label>`, `aria-label` on icon-only buttons, badges always carry text, touch targets ≥ 44px (40px inline chat actions), no emoji, icons are inline stroke SVG with `currentColor`.
- Copy: Settings H1 "Settings.", Home H1 "Articles." with "One shared pool. Everyone sees every article."; button labels as listed in Task 3.

## Review Focus

1. **Double click on an option button** (or Send pressed twice). Only one `POST .../reply` goes out; the buttons disable on the first click and stay disabled until the server's `article` event arrives. Test: Task 9 `sends one reply on a double click`.
2. **Reconnect after the laptop sleeps.** The EventSource reconnects, a new `snapshot` arrives, and the chat shows each message once and the latest status (not a stale spinner). Test: Task 4 `snapshot after reconnect replaces state and dedupes chat`.
3. **Article deleted by a colleague while open.** A `deleted` event (or a 404 on load) shows "This article was deleted." with a link home, never a crash or an endless spinner. Test: Task 10 `shows deleted notice on deleted event`.
4. **A finished article being edited** (status `editing`, `completed_at` set). No Cancel anywhere (Home row, article page, Article View); Keep previous version is offered and works while busy. Test: Task 3 `finished article never offers cancel` and Task 5 `row of an edited article offers keep previous version`.
5. **Settings saved with a value out of range or a model no longer enabled.** The 422 message appears next to the form, the form keeps the user's values, nothing is lost. Test: Task 12 `shows 422 messages and keeps input`.

---

### Task 1: Scaffold, tokens and the app shell

**Files:**
- Create: `frontend/` via `pnpm create next-app@latest frontend --ts --tailwind --eslint --app --src-dir --import-alias "@/*" --use-pnpm` (if the current create-next-app names its flags differently, pick the same choices: TypeScript, Tailwind, ESLint, App Router, `src/`, pnpm), then trim the sample page.
- Create: `frontend/next.config.ts` (`output: "standalone"`), `frontend/.env.development`, `frontend/vitest.config.ts`, `frontend/vitest.setup.ts`
- Create: `frontend/src/app/globals.css`, `frontend/src/app/layout.tsx`, `frontend/src/app/providers.tsx`
- Create: `frontend/src/components/Shell.tsx` (server), `frontend/src/components/NavLinks.tsx` (client), `frontend/src/components/Wordmark.tsx`, `frontend/src/components/Button.tsx`, `frontend/src/components/Badge.tsx`, `frontend/src/components/ConfirmButton.tsx` (client)
- Create: `frontend/public/favicon.svg` (orange rounded tile, white X, radius ≈ 21%)
- Test: `frontend/src/components/Shell.test.tsx`, `frontend/src/components/Button.test.tsx`, `frontend/src/components/ConfirmButton.test.tsx`

**Interfaces:**
- Produces:
  - `package.json` scripts: `dev`, `build`, `start`, `lint` (`eslint .`), `typecheck` (`tsc --noEmit`), `test` (`vitest run`), `gen:api` (Task 2).
  - Tailwind theme names from DESIGN.md tokens: `brand`, `action`, `action-tint`, `action-tint-border`, `action-tint-text`, `link`, `link-hover`, `info-tint`, `info-text`, `success-tint`, `success-border`, `success-text`, `warning-tint`, `warning-tint-2`, `warning-border`, `warning-text`, `ink`, `muted`, `body2`, `bg`, `surface`, `subtle`, `subtle-2`, `border`, `border-input`, `decor`; font vars `--font-heading` (Space Grotesk 500/700), `--font-body` (Source Sans 3 400/600/700).
  - `<Shell>{children}</Shell>`: left nav per DESIGN.md "Layout shell" (wordmark → home; **Start Article** primary link to `/articles/new`; **Start Research** disabled, dashed, "PHASE 2" tag; nav links **Articles** `/`, **Settings** `/settings`, active item `action-tint` by `usePathname()` inside the small client `<NavLinks>`, the rest of the shell is a server component; footer "Internal tool · a Chromeye X experiment"). Nav stacks above content on narrow screens (flex-wrap).
  - `<Button variant="primary" | "secondary" | "danger-text" | "link" …ButtonHTMLAttributes>`; `<Badge tone="success" | "action" | "info" | "warning" | "neutral">text</Badge>`.
  - `<ConfirmButton label variant confirmText confirmLabel cancelLabel="Keep" disabled onConfirm>`: a `Button` that opens a Radix Popover next to it with `confirmText` and two buttons; only the confirm button calls `onConfirm` (Decision 9).
  - `providers.tsx` (`"use client"`): `QueryClientProvider` with `retry: 1`, `refetchOnWindowFocus: true`.

- [ ] **Step 1: Scaffold** with the command above; add deps with `pnpm add @tanstack/react-query openapi-fetch react-markdown remark-gfm @radix-ui/react-popover`, dev deps with `pnpm add -D openapi-typescript vitest @vitejs/plugin-react jsdom @testing-library/react @testing-library/user-event @testing-library/jest-dom`. Vitest: `environment: "jsdom"`, setup imports `@testing-library/jest-dom/vitest`, alias `@` → `src`.
- [ ] **Step 2: Write the failing tests.** `Shell.test.tsx`: renders the wordmark text "Chromeye" + "X" and "Blog Agent"; link "Start Article" has `href="/articles/new"`; "Start Research" is a disabled button containing "PHASE 2"; with `usePathname` mocked to `/settings` the Settings link has `aria-current="page"` and Articles does not. `Button.test.tsx`: `variant="primary"` has class `bg-action`; a disabled button is not clickable (`user.click` doesn't call `onClick`). `ConfirmButton.test.tsx`: clicking the button shows the confirm text and does not call `onConfirm`; clicking the confirm button calls it once and closes the popover; "Keep" and Esc close it without calling it; focus returns to the trigger.
- [ ] **Step 3: Run** `pnpm test` → FAIL (modules missing).
- [ ] **Step 4: Implement** tokens in `globals.css` `@theme`, fonts in `layout.tsx` (`<html lang="en">`, body `bg-bg text-ink font-body`), `Shell`, `NavLinks`, `ConfirmButton`, `Wordmark` (Space Grotesk Bold, "X" in `text-brand` — allowed: large display wordmark per DESIGN.md brand rules), `Button`, `Badge` (radius 999px, always text). Metadata title "Chromeye X · Blog Agent", icon `/favicon.svg`.
- [ ] **Step 5: Run** `pnpm test && pnpm typecheck && pnpm lint && pnpm build` → all pass, `.next/standalone` exists.
- [ ] **Step 6: Commit** `feat(frontend): Next.js scaffold, design tokens, app shell`.

### Task 2: OpenAPI export and the typed API client

**Files:**
- Create: `backend/src/blog_agent/api/openapi.py` (`python -m blog_agent.api.openapi` prints the schema as JSON, sorted keys, 2-space indent, trailing newline)
- Modify: `backend/src/blog_agent/db/models.py` (Decision 2: `Article.pending_interrupt: PendingQuestion | None`, `Article.sources: list[Source]`, `ChatMessage.options: list[Option] | None`; `Source` TypedDict `{title: str, url: str, score: float}` next to the others in `graph/state.py`). Schema only: the run manager keeps passing dicts.
- Test: `backend/tests/api/test_openapi_export.py`
- Create: `frontend/openapi.json` (generated), `frontend/src/api/schema.d.ts` (generated), `frontend/src/api/client.ts`, `frontend/src/api/types.ts`, `frontend/src/api/queries.ts`
- Test: `frontend/src/api/client.test.ts`
- Modify: `frontend/package.json` (`gen:api`: `cd ../backend && uv run python -m blog_agent.api.openapi > ../frontend/openapi.json && cd ../frontend && openapi-typescript openapi.json -o src/api/schema.d.ts`)

**Interfaces:**
- Produces (backend): `def openapi_json() -> str` in `api/openapi.py` (uses `create_app().openapi()`; no lifespan, no DB, no `.env`).
- Produces (`src/api/types.ts`), aliases from `components["schemas"]`: `Article`, `ArticleSummary`, `ChatMessage`, `ArticleDetail`, `ArticleList`, `Counters`, `AppSettings`, `ModelInfo`, `UsageReport`, `Status`, `Sort`, and (generated since Decision 2) `PendingQuestion`, `Option`, `Source`. Narrowed by hand where the backend uses plain `str` or `dict`:
  - `type OptionId = "approve" | "change_topic" | "retry" | "retry_no_thinking" | "lower_cutoff" | "write_anyway" | "one_more_round" | "override" | "finish" | "cancel"`
  (`Option.id` is a plain `str` in the backend, so the id union is kept here; `QuestionKind` comes from the `GateKind` literal and is generated.)
  - Details types, one per kind, plus `detailsOf(q)` that narrows `q.details` by `q.kind`: `PlanDetails {plan, draft, sources, word_target}`, `NoRelevantDetails {cutoff, total_results, best: Source[], queries: string[]}`, `AllWalledDetails {urls: string[], queries: string[]}`, `MaxCyclesDetails {rounds, questions: string[]}`, `ValidatorEmptyDetails {draft, feedback}`, `FinishedDetails {reached_max_feedbacks: boolean, last_validator_feedback: string}`. Check each field against the gate that builds it before writing the type.
  - `function pendingQuestion(a: Article): PendingQuestion | null`
  - `type StreamEvent = {type:"snapshot", data: ArticleDetail} | {type:"article", data: Article} | {type:"chat", data: ChatMessage} | {type:"progress", data:{text:string}} | {type:"deleted"}`
- Produces (`src/api/client.ts`): `api` (an `openapi-fetch` client with `baseUrl = process.env.NEXT_PUBLIC_API_BASE ?? ""`), `class ApiError extends Error { status: number; messages: string[] }`, `async function call<T>(p: Promise<{data?: T; error?: unknown; response: Response}>): Promise<T>` (throws `ApiError`), `function apiUrl(path: string): string` (for EventSource and the `.md` link).
- Produces (`src/api/queries.ts`), TanStack hooks, keys `["articles", q, sort]`, `["article", id]`, `["settings"]`, `["models"]`, `["companies"]`, `["usage", month]`:
  `useArticles(q, sort)` (refetchInterval 5000), `useArticle(id)`, `useCompanies()`, `useModels()`, `useSettings()`, `useUsage(month)`; mutations `useCreateArticle()`, `useReply(id)`, `useRetry(id)`, `useRevert(id)`, `useCancel(id)`, `useDelete(id)`, `useSaveSettings()`, `useResetSettings()`. Each article mutation writes the returned `Article` into `["article", id]` (keeping messages), invalidates `["articles"]`, and on a 409 refetches `["article", id]`.

- [ ] **Step 1: Write the failing backend test** `test_frontend_schema_is_current`: `json.loads(openapi_json()) == json.loads(Path("../frontend/openapi.json").read_text())`, failure message "run `pnpm gen:api` in frontend/". And `test_export_needs_no_env`: with `DATABASE_URL` unset, `openapi_json()` returns JSON containing path `/api/articles/{article_id}/revert`. And `test_question_payload_is_typed`: the schema of `Article.pending_interrupt` references `PendingQuestion`, whose `options` items reference `Option` with `needs_text`; `Article.sources` items reference `Source`. Existing API tests must still pass unchanged.
- [ ] **Step 2: Run** `uv run pytest tests/api/test_openapi_export.py -q` → FAIL.
- [ ] **Step 3: Implement** `api/openapi.py`, then run `pnpm gen:api` in `frontend/`.
- [ ] **Step 4: Run** the backend test → PASS.
- [ ] **Step 5: Write the failing frontend tests** (`client.test.ts`, stub `fetch` with `vi.stubGlobal`): a 422 with `{"detail":[{"loc":["body","company"],"msg":"Unknown company","type":"value_error"}]}` throws `ApiError` with `status 422`, `messages ["Unknown company"]`; a 409 with `{"detail":"Not waiting for a reply"}` gives `messages ["Not waiting for a reply"]`; a 500 with a non-JSON body gives `messages ["Server error (500)"]`; a network failure gives `status 0`, `messages ["Can't reach the API"]`; `pendingQuestion` returns `null` for `pending_interrupt: null` and the object otherwise; `apiUrl("/api/articles/x/events")` prefixes `NEXT_PUBLIC_API_BASE`.
- [ ] **Step 6: Implement** `client.ts`, `types.ts`, `queries.ts`. Run `pnpm test && pnpm typecheck` → PASS.
- [ ] **Step 7: Commit** `feat: OpenAPI export and typed frontend API client`.

### Task 3: Status and action rules

The CLAUDE.md "Build notes for Plan 3" as two pure modules. Every component asks these, never `article.status` directly, for what to show.

**Files:**
- Create: `frontend/src/lib/stages.ts`, `frontend/src/lib/status.ts`, `frontend/src/lib/options.ts`, `frontend/src/lib/format.ts`
- Test: `frontend/src/lib/status.test.ts`, `frontend/src/lib/options.test.ts`, `frontend/src/lib/format.test.ts`

**Interfaces:**
- Produces:
  - `STAGES: readonly string[]` (Global Constraints, verbatim); `stageName(n: number): string` (1-based; out of range → `"Unknown stage"`).
  - `isBusy(a: Pick<Article,"status">): boolean`
  - `badge(a: Article | ArticleSummary): { text: string; tone: BadgeTone }` with:
    | Condition | Text | Tone |
    |---|---|---|
    | `completed` | `Completed` | success |
    | `needs_input`, kind `plan_approval` | `Waiting: approve plan` | action |
    | `needs_input`, other kind | `Needs input: <stage name>` | warning |
    | `queued` | `Queued` | info |
    | `researching` | `Researching topic…` (round > 1: `Researching, round N`; summary has no round, so `Researching topic…`) | info |
    | `writing` | `Writing the article…` | info |
    | `validating` | `Feeding back (agent)…` | info |
    | `editing` | `Editing · round N` (`edit_round`; summary: `Editing`) | info |
    | `failed` | `Failed at <stage name of failed_stage ?? stage>` | warning |
    | `cancelled` | `Cancelled` | neutral |
    For a summary, the kind is `pending_kind`.
  - `actions(a: Article | ArticleSummary, inFlight: boolean): Actions` where `interface Actions { reply: boolean; retry: boolean; revert: boolean; cancel: boolean; delete: boolean; download: boolean; primary: "retry" | "revert" | null }`:
    - `reply` = `!busy && !inFlight && (status === "needs_input" || status === "completed")`
    - `retry` = `status === "failed" && !inFlight`
    - `revert` = `completed_at != null && ["editing","failed","needs_input"].includes(status)` (allowed while busy; `!inFlight`)
    - `cancel` = `completed_at == null && status !== "cancelled"` (allowed while busy; `!inFlight`)
    - `delete` = `!busy && !inFlight`
    - `download` = `word_count > 0` (summary) / `article_md !== ""` (article)
    - `primary` = `"revert"` when failed with `completed_at` set, `"retry"` when failed without it, else `null`
  - `visibleOptions(q: PendingQuestion): Option[]`: drops `cancel` always (Decision 1); drops `retry_no_thinking` when `kind === "empty_output"` and `retry_node` is `"write"` or `"write_with_feedback"`; `finished` → `[]`.
  - `replyPlaceholder(q: PendingQuestion | null, armed: Option | null): string`: armed `change_topic` → `New topic…`; armed `override` → `Your feedback for the writer…`; kind `plan_approval` → `Feedback on the plan…`; `finished` → `Tell me what to change…`; else `Reply…`.
  - `lostReply(a: Article, messages: ChatMessage[]): boolean` = failed and last message `role === "user"` (Decision 6).
  - `format.ts`: `formatInt(n)` (thousands with a no-break space: `2 000`), `formatDate(iso)` → `DD.MM.YYYY HH:mm` local, `formatCost(usd)` → `$0.12` (2 decimals; under 0.01 but above 0 → `<$0.01`), `companyLabel("streameye")` → `Streameye`.
  - Button copy constants in `status.ts`: `LABEL = { cancel: "Cancel article", revert: "Keep previous version", retry: "Retry from last checkpoint", delete: "Delete", download: "Download .md", edit: "Edit article", start: "Start article" }`.

- [ ] **Step 1: Write the failing tests.** `status.test.ts` is table-driven over a `makeArticle(overrides)` factory, at least: each row of the badge table; `finished article never offers cancel` (`completed_at` set, every status → `cancel false`); `editing` with `completed_at` → `revert true`, `reply false`, `delete false`; `failed` with `completed_at` → `primary "revert"`, `retry true`; `failed` without → `primary "retry"`, `revert false`; `needs_input` → `reply true`, `cancel true`; `researching` → `reply false`, `cancel true`, `delete false`; `inFlight` true → `reply`, `retry`, `revert`, `cancel`, `delete` all false; `cancelled` → only `delete` (and `download` if text). `options.test.ts`: plan question keeps `approve`; `no_relevant_results` drops `cancel`, keeps 3; `empty_output` with `retry_node "write"` and `"write_with_feedback"` drops `retry_no_thinking`, with `"analyser"` keeps it; `finished` → `[]`; placeholders as listed; `lostReply` true only for failed + last user message. `format.test.ts`: `formatInt(2000) === "2 000"`, `formatCost(0.004) === "<$0.01"`, `formatCost(0) === "$0.00"`, `companyLabel`.
- [ ] **Step 2: Run** `pnpm test -- src/lib` → FAIL.
- [ ] **Step 3: Implement** the four modules.
- [ ] **Step 4: Run** `pnpm test -- src/lib` → PASS.
- [ ] **Step 5: Commit** `feat(frontend): status, action and option rules`.

### Task 4: Live article stream

**Files:**
- Create: `frontend/src/lib/stream.ts` (pure reducer), `frontend/src/hooks/useArticleStream.ts`
- Create: `frontend/src/test/FakeEventSource.ts` (test helper)
- Test: `frontend/src/lib/stream.test.ts`, `frontend/src/hooks/useArticleStream.test.tsx`

**Interfaces:**
- Consumes: `StreamEvent`, `ArticleDetail`, `apiUrl` (Task 2).
- Produces:
  - `interface LiveState { detail: ArticleDetail | null; progress: string[]; deleted: boolean }`
  - `function applyEvent(s: LiveState, e: StreamEvent): LiveState`: `snapshot` replaces `detail` (messages deduped and sorted by `id`), keeps `progress`; `article` replaces `detail.article` (ignored when `detail` is null); `chat` inserts unless the `id` is present, keeps order by `id`; `progress` appends `text`, keeps the last 50; `deleted` sets `deleted: true`.
  - `function useArticleStream(id: string, opts?: { eventSource?: (url: string) => EventSource }): { progress: string[]; deleted: boolean; connection: "open" | "connecting" | "closed" }`. Opens `apiUrl(\`/api/articles/${id}/events\`)`, listens for the named events `snapshot`, `article`, `chat`, `progress`, `deleted`, applies them with `applyEvent`, and writes `detail` into query key `["article", id]` (so `useArticle` and the stream share one cache). Closes on `deleted` and on unmount. `connection` is `connecting` after an `error` while `readyState` is `CONNECTING`, `closed` when `CLOSED` (then it refetches `["article", id]` once, which surfaces a 404).

- [ ] **Step 1: Write the failing tests.** `stream.test.ts`: `chat` with an existing id leaves messages unchanged; out-of-order chat ids end sorted; `snapshot after reconnect replaces state and dedupes chat` (state with messages 1,2 + a chat 3, then a snapshot holding 1,2,3,4 → exactly ids [1,2,3,4] and the snapshot's article); progress capped at 50; `deleted` sets the flag. `useArticleStream.test.tsx` with `FakeEventSource` (records the URL, lets the test `emit(type, data)`, `fail(readyState)`): after `emit("snapshot")` the query cache holds the detail; after `emit("deleted")` `deleted` is true and the source is closed; unmount closes the source; `fail(CONNECTING)` → `connection "connecting"`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `stream.ts`, `FakeEventSource.ts`, `useArticleStream.ts`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(frontend): live article stream with reconnect and dedupe`.

### Task 5: Home: the article list

**Files:**
- Create: `frontend/src/app/page.tsx`, `frontend/src/components/home/ArticleRow.tsx`, `frontend/src/components/home/ListControls.tsx`, `frontend/src/components/ArticleActions.tsx`
- Test: `frontend/src/components/home/ArticleRow.test.tsx`, `frontend/src/app/page.test.tsx`

**Interfaces:**
- Consumes: `useArticles`, `useRevert`, `useCancel`, `useDelete`, `badge`, `actions`, `LABEL`, format helpers.
- Produces: `<ArticleActions article inFlight onError />` — the action bar (Decision 12, "Screen states and controls"): Retry / Keep previous version / Cancel article / Delete as `actions()` allows, the `primary` one emphasised, the destructive ones as `<ConfirmButton>` (Decision 9) with their mutation; reused by Tasks 7 and 11. `href(a: ArticleSummary): string` in `ArticleRow.tsx`: `status === "completed"` → `/articles/{id}/view`, else `/articles/{id}`.

Layout per DESIGN.md "Home" and `Main.dc.html`: header image placeholder (~1100×160, `subtle`, `aria-hidden`), H1 "Articles.", subline, counter pills (`<total> total`, `<in_progress> in progress`), search input (label "Filter", placeholder "Title, author or company"), sort select (Latest first `date_desc`, Oldest first `date_asc`, Title A–Z `title_asc`, Title Z–A `title_desc`). Row: title link (`text-link`), meta `date · author · N words · Company` (+ ` · $cost` when `cost_usd > 0`), badge, actions. Empty list: "No articles yet. Start one with Start Article." Search is debounced 300 ms and sent as `q`.

- [ ] **Step 1: Write the failing tests.** `ArticleRow.test.tsx`: completed row links to `/articles/{id}/view`, a researching row to `/articles/{id}`; meta line text `07.12.2026 14:02 · Nick · 2 000 words · Streameye`; `row of an edited article offers keep previous version` (`editing`, `completed_at` set → button "Keep previous version", no "Cancel article", Delete disabled); a `needs_input` row shows "Cancel article" and an enabled Delete; clicking Delete opens the popover "Delete this article for everyone?" and sends nothing; its **Delete** button calls `DELETE /api/articles/{id}` once; **Keep** sends nothing. `page.test.tsx` (fake fetch): renders counters "3 total" / "2 in progress" from the response; typing in Filter sends `q=codec` after debounce; choosing "Title A–Z" sends `sort=title_asc`; empty list shows the empty text.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(frontend): Home article list with filter, sort and row actions`.

### Task 6: New Article form

**Files:**
- Create: `frontend/src/app/articles/new/page.tsx`, `frontend/src/components/article/ArticleForm.tsx`, `frontend/src/lib/author.ts`
- Test: `frontend/src/components/article/ArticleForm.test.tsx`, `frontend/src/lib/author.test.ts`

**Interfaces:**
- Consumes: `useCompanies`, `useCreateArticle`, `companyLabel`.
- Produces: `getAuthor(): string`, `setAuthor(name: string): void` (localStorage key `blogAgent.author`, safe when storage throws); `<ArticleForm mode="new" | "readonly" article? />` — `readonly` shows topic, company and author of an existing article as read-only fields (used by Task 10).

Page: the same two-column layout as the article screen, with an empty Progress Panel ("Start an article to see research progress here.") and the form in the right column: "Article title / topic" (required, max 500), "Company" select (options from `/api/companies`, value lower case, label `companyLabel`), "Author" (max 100, prefilled from `getAuthor()`), button **Start article**. On success: `setAuthor(author)`, `router.push(/articles/{id})`. On error: the `ApiError.messages` below the button; inputs keep their values; the button is disabled while the request is in flight.

- [ ] **Step 1: Write the failing tests:** companies load as options with labels `Chromeye`, `Streameye`; submit posts `{"topic":"Video codecs","company":"streameye","author":"Nick"}` and navigates to `/articles/<id>` (mock `next/navigation`); empty topic → button disabled; a 422 "Unknown company" shows that text and keeps the topic; double click posts once; `author.ts` round-trips and returns `""` when `localStorage.getItem` throws.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(frontend): New Article form`.

### Task 7: Progress Panel header, stage bar and live progress

**Files:**
- Create: `frontend/src/components/article/StageBar.tsx`, `frontend/src/components/article/ProgressHeader.tsx`, `frontend/src/components/article/LiveProgress.tsx`, `frontend/src/components/Markdown.tsx`
- Test: `frontend/src/components/article/StageBar.test.tsx`, `frontend/src/components/article/ProgressHeader.test.tsx`

**Interfaces:**
- Produces:
  - `<StageBar current={stage} round={research_round} failed={boolean} />`: an `<ol>` of the six stages; stages before `current` = done (ink bar), `current` = brand bar + bold label + `aria-current="step"`, after = upcoming (border bar, muted label); stage 1 label gets ` · round N` when `round > 1`. `current = 6` with `status completed` marks all done.
  - `<ProgressHeader article inFlight />`: H1 title (Panel H1 24px), timestamp line (`Started <date>`, `Completed <completed_at>` when completed, `Paused <updated_at>` when needs_input), badge, `<ArticleActions>` (plus **Download .md** and **Open in Article View** when completed), spend line `Spend $X · N in / N out tokens · <thinking_model> / <fast_model>`, and the StageBar.
  - `<LiveProgress article progress />`: when busy, an info-tint box with a spinner (`aria-live="polite"`), `article.progress_note` (or the badge text), and the last 5 progress lines; hidden otherwise. When `researching`, also the sources found so far (`article.sources`: title links, `rel="noreferrer" target="_blank"`).
  - `<Markdown>{md}</Markdown>`: `react-markdown` + `remark-gfm`, links open in a new tab with `rel="noreferrer"`, no raw HTML.

- [ ] **Step 1: Write the failing tests:** stage 2 current → first item done, second has `aria-current="step"`, others upcoming; round 3 shows "Researching topic · round 3"; header shows "Spend $0.12 · 12 345 in / 4 567 out tokens"; a `failed` article with `completed_at` shows "Keep previous version" as the primary button and "Retry from last checkpoint" as secondary in the header; a `researching` article shows "Cancel article" and a disabled "Delete"; `Markdown` renders a GFM table and does not render `<script>` from raw HTML.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(frontend): progress header, stage bar, live progress`.

### Task 8: Progress Panel body: questions and results

What sits below the header for each state (DESIGN.md "New Article" states; mockups `NewArticle-Plan`, `-Failure`, `-Completed`).

**Files:**
- Create: `frontend/src/components/article/ProgressBody.tsx` and, in `frontend/src/components/article/sections/`: `PlanSection.tsx`, `SearchFailure.tsx`, `MaxCycles.tsx`, `EmptyOutput.tsx`, `ValidatorEmpty.tsx`, `CompletedSection.tsx`, `FailedBanner.tsx`, `CancelledBanner.tsx`, `DraftSection.tsx`
- Test: `frontend/src/components/article/ProgressBody.test.tsx`

**Interfaces:**
- Consumes: `pendingQuestion`, `detailsOf`, `lostReply`, `stageName`. No action buttons here (Decision 12).
- Produces: `<ProgressBody article messages />` choosing by status and `pending_interrupt.kind`:
  | State | Shows |
  |---|---|
  | `plan_approval` | H2 "Plan", `Draft N · N sources · target N words`, plan Markdown (`details.plan`) |
  | `no_relevant_results` | Warning banner with the question message; "Queries used" list; "Best results" (title link + score to 2 decimals) |
  | `all_walled` | Warning banner; queries; walled URLs |
  | `no_queries` | Warning banner only |
  | `max_cycles` | Warning banner; "Open questions" list (`details.questions`) |
  | `empty_output` | Warning banner (message); plan below if `plan_md` |
  | `validator_empty` | Warning banner; plan (collapsed `<details>`), "Last draft" (`details.draft` Markdown), "Feedback so far" box (`details.feedback`, hidden when empty) |
  | `completed` / `finished` | Success banner `Completed · N words` plus ` · validator stopped at the feedback limit` when `details.reached_max_feedbacks` (the article row doesn't record the cycle count, and Settings may have changed since), link **Open in Article View**; approved plan collapsed; **Last validator feedback (not applied)** warning box when `details.last_validator_feedback` is non-empty; the article Markdown |
  | `writing`, `validating`, `editing` | plan collapsed; `DraftSection` with `article_md` when non-empty; `last_feedback_md` in the feedback box when non-empty |
  | `failed` | Warning banner `Failed at <stage name>` + `error` + "Use Retry from last checkpoint above." (or "Keep previous version above" when `completed_at` is set); the lost-reply line when `lostReply` |
  | `cancelled` | Neutral banner "This article was cancelled." |
  | `queued`, `researching` | nothing extra (LiveProgress covers it); plan collapsed if `plan_md` |

- [ ] **Step 1: Write the failing tests** (one `render` per row of the table, `makeArticle` factory): plan shows "Draft 2 · 9 sources · target 2 000 words" and the plan's heading; `no_relevant_results` lists both queries and "0.42"; `validator_empty` shows "Last draft" and hides the feedback box when feedback is `""`; completed with `reached_max_feedbacks` shows "Last validator feedback (not applied)" and "Open in Article View" linking to `/articles/{id}/view`; failed shows its banner text and no buttons; failed whose last message is from the user shows "Your last reply was not applied. Retry will ask the question again."; cancelled shows its banner.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(frontend): Progress Panel states`.

### Task 9: Chat panel

**Files:**
- Create: `frontend/src/components/chat/ChatPanel.tsx`, `frontend/src/components/chat/ChatBubble.tsx`, `frontend/src/components/chat/ReplyBox.tsx`
- Test: `frontend/src/components/chat/ChatPanel.test.tsx`

**Interfaces:**
- Consumes: `actions`, `visibleOptions`, `replyPlaceholder`, `useReply`, `getAuthor`.
- Produces: `<ChatPanel article messages inFlight onClose? />`. The chat only answers the pending question; it has no Cancel, Keep previous version, Retry or Delete (Decision 12).
  - Bubbles: `agent` left, `subtle` bubble, label "AGENT" (`text-link`, 12px bold uppercase); `user` right, `action-tint` bubble, label = `author` uppercased or "YOU"; `system` centred muted line. Past messages with `chosen_option` show `→ <label of that option>` under the bubble. Auto-scroll to the newest message.
  - Option buttons: inside the agent's bubble, under its text, stacked full width (40px); the `primary` option has the orange outline, the others grey; a filled orange button only when it is the single option (Approve plan). Only on the **last agent message**, only when `actions().reply` and `pending_interrupt` is set, from `visibleOptions()` (primary option → primary button). Clicking an option without `needs_text` posts `{option, author}`; with `needs_text` arms the reply box (Decision 5).
  - ReplyBox: label "Reply", textarea (placeholder from `replyPlaceholder`), Send icon button `aria-label="Send"`; Enter sends, Shift+Enter is a newline; posts `{text, author}` or, armed, `{option, text, author}`; disabled when `!actions().reply`, with the hint "The agent is working. You can reply when it asks." while busy; max 10 000 characters (counter shown above 9 000). The textarea keeps its text when a reply fails; it clears on success.
  - In-flight state comes from the screen (`useArticleInFlight`, Task 10), shared with the action bar.
  - Errors from any chat action show under the reply box (`ApiError.messages`).

- [ ] **Step 1: Write the failing tests** (fake fetch): renders agent/user/system bubbles in id order; `sends one reply on a double click` (double click "Approve plan" → one `POST /reply` with `{"option":"approve","author":"Nick"}`); plan question shows "Approve plan" and no "Cancel article" (it lives in the action bar), and an option with id `cancel` is never rendered; clicking "Change topic and retry" with an empty box sends nothing and changes the placeholder to "New topic…", then typing "AV1 licensing" + Enter posts `{"option":"change_topic","text":"AV1 licensing","author":"Nick"}`; free text on a `finished` article posts `{"text":…}`; while `researching` the textarea and Send are disabled and the hint shows; clicking an arming option then "×" restores the normal placeholder; a 409 shows its detail text and keeps the typed text; empty_output with `retry_node "write"` shows "Retry" but not "Retry without thinking".
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(frontend): chat panel with options, reply box and busy lock`.

### Task 10: The article screen (`/articles/[id]`)

**Files:**
- Create: `frontend/src/app/articles/[id]/page.tsx`, `frontend/src/components/article/ArticleScreen.tsx`
- Test: `frontend/src/components/article/ArticleScreen.test.tsx`

**Interfaces:**
- Consumes: `useArticle`, `useArticleStream`, `ProgressHeader`, `LiveProgress`, `ProgressBody`, `ArticleForm mode="readonly"`, `ChatPanel`.
- Produces: `useArticleInFlight(id): { inFlight: boolean; run<T>(p: Promise<T>): Promise<T> }` — true from the first click of any article mutation (chat or action bar) until it settles **and** the next `article` event arrives, so a second click can't fire. `app/articles/[id]/page.tsx` is a server component that awaits `params` and renders `<ArticleScreen id={id} />` (Decision 11).
- Produces: `<ArticleScreen id eventSource? />` (client) — two columns per the mockups: Progress Panel (main) and right column (readonly form + chat). Loading: a skeleton panel. 404 on load or a `deleted` event: "This article was deleted." with a link "← All articles". `connection === "connecting"`: a small muted "Reconnecting…" line in the header. Document title = article title.

- [ ] **Step 1: Write the failing tests** (fake fetch + `FakeEventSource`): a snapshot with a plan question renders the plan and the "Approve plan" button; an `article` event moving to `writing` disables the reply box without a reload; a `chat` event appends the agent bubble once even if the same id arrives again; `shows deleted notice on deleted event`; a 404 on load shows the same notice; a `progress` event text appears in the live box; while a reply is in flight, the header's Delete and Cancel article are disabled too; an `editing` article with `completed_at` shows "Keep previous version" in the header and no "Cancel article" anywhere.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(frontend): article screen wired to the live stream`.

### Task 11: Article View (`/articles/[id]/view`)

**Files:**
- Create: `frontend/src/app/articles/[id]/view/page.tsx`, `frontend/src/components/article/ArticleView.tsx`
- Test: `frontend/src/components/article/ArticleView.test.tsx`

**Interfaces:**
- Consumes: `useArticle`, `useArticleStream`, `ChatPanel`, `Markdown`, `badge`, `actions`, `apiUrl`.
- Produces: `app/articles/[id]/view/page.tsx` (server, awaits `params`) and `<ArticleView id eventSource? />` (client) per DESIGN.md "Article View" and `ArticleView.dc.html`: "← All articles", **Download .md** (an `<a href={apiUrl(/api/articles/{id}/export.md)} download>`, shown when `actions().download`), **Edit article** toggle button (`aria-pressed`, opens/closes the chat column), and `<ArticleActions>` (Keep previous version while an edit pass runs, Delete); cover placeholder (~900×220); badge; H1 title; meta `date · author · N words · Company · Spend $X`; article Markdown. The chat opens by itself when status is `editing` or `needs_input`. While busy the chat shows the agent "working…" bubble with `progress_note` (e.g. "Reviewer pass 1 of up to 2."). An article that never completed (`article_md` empty) shows "This article isn't finished yet." with a link to `/articles/{id}`. Same deleted/404 handling as Task 10.

- [ ] **Step 1: Write the failing tests:** completed article renders title, meta and body, and the Download link points at `…/export.md`; clicking "Edit article" sets `aria-pressed="true"` and shows the chat with placeholder "Tell me what to change…"; sending "Shorter intro" posts `{"text":"Shorter intro","author":…}`; an `article` event to `editing` shows the badge "Editing · round 1" and "Keep previous version", and hides "Cancel article"; an unfinished article shows the not-finished text and link.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(frontend): Article View with download and edit chat`.

### Task 11a: Article details (Decision 13)

Mockup (approved 2026-12-10): https://claude.ai/artifact/Q4bTycMwZPenBUjWGqQCAR. Read the artboards before building; the owner may have adjusted them by hand.

**Files:**
- Modify: `backend/src/blog_agent/db/repo.py`, `backend/src/blog_agent/api/articles.py` (`GET /api/articles/{id}/usage` → `list[StepUsage]`, `StepUsage {role, model_id, calls, input_tokens, output_tokens, cost_usd}` from `llm_calls` grouped by role and model; 404 for an unknown article), `docs/api.md`
- Test: `backend/tests/api/test_article_usage.py` (pg, not live)
- Create: `frontend/src/components/article/ArticleDetails.tsx`, `frontend/src/lib/sources.ts` (`citedSources(articleMd, sources)`: maps each source URL found in the article's `## Sources` list to its `[n]`)
- Modify: `ArticleView.tsx` (right column gets tabs **Details** / **Edit chat**; Details is the default for a completed article, Edit chat opens by itself as in Task 11), `ProgressHeader.tsx` (the spend line becomes the fact pills from the mockup; "Sources found so far" and "Spend by step" as collapsed `<details>`)
- Test: `frontend/src/components/article/ArticleDetails.test.tsx`, `frontend/src/lib/sources.test.ts`

Contents (mockup): stat tiles (Spend + calls, Tokens in/out, Length vs `word_target`, Time from `created_at` to `completed_at`), **Spend by step** table (step label from role: `query_gen` "Query generation", `query_select` "Query selection", `router` "Reply routing", `analyser` "Analyser (plan)", `writer` "Writer", `validator` "Validator"; model with local/cloud), **Models** (thinking, fast, local/cloud tag), **Run history** (started, completed, last change, research rounds, edit passes), **Sources** (`[n]` tag when cited, domain, relevance score, "Cited only" filter). The usage query refetches when an `article` event changes `cost_usd`.

- [ ] Steps as in the other tasks: failing tests (backend grouping and 404; `citedSources` on an article with three cited of six sources; Details renders the table total equal to `cost_usd`), implement, pass, regenerate the client (`pnpm gen:api`), commit `feat: article details tab and per-step spend`.

### Task 12: Settings and spend

**Files:**
- Create: `frontend/src/app/settings/page.tsx`, `frontend/src/components/settings/SettingsForm.tsx`, `frontend/src/components/settings/UsageReport.tsx`
- Test: `frontend/src/components/settings/SettingsForm.test.tsx`, `frontend/src/components/settings/UsageReport.test.tsx`

**Interfaces:**
- Consumes: `useSettings`, `useModels`, `useSaveSettings`, `useResetSettings`, `useUsage`, `formatCost`, `formatInt`.
- Produces: the Settings page per DESIGN.md and `Settings.dc.html`, H1 "Settings.", intro "Shared by everyone. Models are fixed per article when it starts; the other values apply from an article's next step."
  - **Models:** "Thinking model (planning, writing, validating)" = models whose `use_for` includes `thinking`; "Fast model (queries, selection, routing)" = `use_for` includes `fast`. Option label `<label>` plus ` · cloud` when `local` is false. Note under a cloud choice: "Sends sources and drafts to the provider." Note when both are local and different: "Two different local models may cause model reloads on the GPU."
  - **Article and research** (number inputs with min/max/step from `AppSettings` in `runs/settings.py`): Article word target (300–6000, step 100), Relevance cutoff (0.1–0.95, step 0.05), Max research rounds (1–6), Max validator feedback cycles (0–5), Search results per query (1–10), Max characters per source (2000–50000, step 1000).
  - **Save** (PUT the whole object; "Saved." on success), **Reset to defaults** (`<ConfirmButton>` "Reset all settings to their defaults for everyone?", then POST reset and load the returned values). Errors: `ApiError.messages` above the buttons; the form keeps what the user typed.
  - `<UsageReport />`: H2 "Spend", `<input type="month">` defaulting to the current month, table Model · Calls · Input tokens · Output tokens · Cost, total row `total_cost_usd`; empty month: "No model calls this month."

- [ ] **Step 1: Write the failing tests:** dropdowns list only models of the right `use_for`, cloud ones suffixed " · cloud"; choosing two different local models shows the GPU note; Save sends the full object with the edited `word_target: 2500`; `shows 422 messages and keeps input` (422 with msg "thinking_model x is not an enabled thinking model" shows that text and the inputs still hold the edited values); Reset opens its popover and sends nothing until **Reset** is clicked; **Keep** sends nothing; UsageReport for `2026-12` requests `month=2026-12`, shows a row and the total `$1.23`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(frontend): Settings and monthly spend`.

### Task 13: Docs, status and manual acceptance

**Files:**
- Create: `frontend/README.md` (dev run, `gen:api`, tests, env var)
- Modify: `docs/api.md` (a "Frontend" pointer: regenerate the client after any API change), `README.md` (how to run all three in dev), `CLAUDE.md` (Status: Plan 3 built; Next steps: Plan 4; any plan-time decision that changed during the build, as for Plans 1 and 2)

- [ ] **Step 1: Write the docs.** Dev run: Postgres (`docker compose -f deploy/docker-compose.yml up -d db`), API (command from `docs/api.md`), `cd frontend && pnpm dev` → `http://localhost:3000`.
- [ ] **Step 2: Full check:** `cd frontend && pnpm typecheck && pnpm lint && pnpm test && pnpm build`; `cd backend && uv run pytest -q` → all pass (paste the counts in the commit message body).
- [ ] **Step 3: Manual run-through with the owner** against the real local model, ticking each: create → researching with live progress and sources → plan → feedback regenerates the plan (Draft 2) → approve → writing → validating → completed banner and Article View → Download .md opens with front matter → Edit article feedback → editing → completed again → Keep previous version during a second edit → Home counters and badges follow along in a second browser tab → Settings save/reset → Spend shows the month. Force one recoverable failure (Settings: relevance cutoff 0.95) and use "Lower the relevance cutoff and retry". Stop the API mid-run, restart it, and check the article shows "Failed at …" with Retry working. Record what failed as follow-ups in CLAUDE.md.
- [ ] **Step 4: Commit** `docs: Plan 3 UI built, dev run instructions`.
