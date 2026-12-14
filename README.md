# Chromeye X · Blog Agent

A LangGraph agent that researches a topic, plans a blog article, writes it in a company's tone of voice and checks it, with a human approving the plan and giving feedback along the way. It runs on any local OpenAI-compatible model server (private by default), with optional cloud models (OpenAI, Claude).

**Status:** the graph package, CLI, API, web UI and Docker deployment are built.

## Run it in dev
Three processes, each in its own terminal (needs a filled `.env`, see `.env.example`):

```sh
deploy/compose.sh up -d db                                           # Postgres
cd backend && uv run uvicorn blog_agent.api.app:app --reload --port 8000 --workers 1 --timeout-graceful-shutdown 3   # API
cd frontend && pnpm install && pnpm dev                              # UI at http://localhost:3000
```
Details: [API](docs/api.md), [frontend](frontend/README.md).

## Deploy
`deploy/bundle.sh` on the Mac, then Claude Code on the server follows `deploy/DEPLOY_AGENT.md`. See [docs/deploy.md](docs/deploy.md).

Spending limit: set `MONTHLY_SPEND_CAP_USD` in `.env` to stop articles that use paid (cloud) models once the month's recorded spend reaches it (empty: no limit). It can only be changed in `.env` (restart the API); the UI shows it read-only.

## Docs
- [Dev and deploy](docs/deploy.md): the two workflows, and adding models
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
