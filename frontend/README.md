# Blog Agent frontend

Next.js (App Router, TypeScript) UI for the Blog Agent: Home list, New Article (chat + progress panel), Article View and Settings. It talks to the FastAPI backend (`docs/api.md`) and follows `docs/design/DESIGN.md`.

## Prerequisites
- Node 20 or newer
- pnpm 11 (`packageManager` in `package.json`; `corepack enable` picks it up)
- The API and Postgres running (see the root `README.md`)

## Dev run
```sh
cd frontend
pnpm install
pnpm dev          # http://localhost:3000
```
The API address comes from `NEXT_PUBLIC_API_BASE`, set to `http://localhost:8000` in `.env.development`. In production it is empty, so the browser calls `/api/...` on its own origin (the reverse proxy routes it to the API).

## API client
`openapi.json` and `src/api/schema.d.ts` are generated from the backend. After any API change run:
```sh
pnpm gen:api
```
and commit both files. The backend test `test_frontend_schema_is_current` fails when they are stale.

## Checks
```sh
pnpm typecheck
pnpm lint
pnpm test         # vitest
pnpm build
```

## Layout of `src/`
- `app/`: routes (`/`, `/articles/new`, `/articles/[id]`, `/articles/[id]/view`, `/settings`), layout, providers
- `components/`: UI by area (`article/`, `chat/`, `home/`, `settings/`) plus shared pieces (Button, Badge, Markdown, Shell)
- `api/`: typed client (`client.ts`), React Query hooks (`queries.ts`), type aliases (`types.ts`), generated `schema.d.ts`
- `lib/`: pure helpers (status, stages, options, sources, formatting, SSE parsing)
- `hooks/`: `useArticleStream` (SSE), `useArticleInFlight` (locks actions while a call is pending)
- `test/`: factories and a fake `EventSource` for tests
