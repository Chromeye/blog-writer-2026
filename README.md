# Chromeye X · Blog Agent

A LangGraph agent that researches a topic, plans a blog article, writes it in a company's tone of voice and checks it, with a human approving the plan and giving feedback along the way. It runs on any local OpenAI-compatible model server (private by default), with optional cloud models (OpenAI, Claude).

**Status:** the graph package, CLI, API and web UI are built (Plan 4, deployment, is next).

## Run it in dev
Three processes, each in its own terminal (needs a filled `.env`, see `.env.example`):

```sh
deploy/compose.sh up -d db                                           # Postgres
cd backend && uv run uvicorn blog_agent.api.app:app --reload --port 8000 --workers 1 --timeout-graceful-shutdown 3   # API
cd frontend && pnpm install && pnpm dev                              # UI at http://localhost:3000
```
Details: [API](docs/api.md), [frontend](frontend/README.md).

## Run the full stack in Docker
`deploy/compose.sh up -d --build` runs Postgres, the API and the web UI (what a server runs). To test that setup on a dev machine behind a small proxy: `deploy/local-test.sh up` (http://localhost:8088), then `deploy/local-test.sh down`. Install, proxy, backups and moving data: [docs/deploy.md](docs/deploy.md).

Spending limit: set `MONTHLY_SPEND_CAP_USD` in `.env` to stop articles that use paid (cloud) models once the month's recorded spend reaches it (empty: no limit). It can only be changed in `.env` (restart the API); the UI shows it read-only.

## Docs
- [Deployment](docs/deploy.md): install on a Docker host, reverse proxy, moving articles, updates, backups and restore
- [Phase 1 functionality](functionality_overview.md)
- [Technical design](docs/plans/2026-12-07-technical-design.md): stack (Next.js, FastAPI + LangGraph, Postgres), graph, human-in-the-loop, API, deployment
- [Plan 1: graph package + CLI](docs/plans/2026-12-07-plan-1-graph-package.md)
- [API](docs/api.md) and [frontend](frontend/README.md)
- [UI design](docs/design/DESIGN.md)
- [`models.json` field guide](docs/models-json.md)

## Licence
[MIT](LICENSE)

## Maintainer
Nick Dimitrov · snoop088@gmail.com
