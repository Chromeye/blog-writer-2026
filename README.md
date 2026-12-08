# Chromeye X · Blog Agent

A LangGraph agent that researches a topic, plans a blog article, writes it in a company's tone of voice and checks it, with a human approving the plan and giving feedback along the way. It runs on any local OpenAI-compatible model server (private by default), with optional cloud models (OpenAI, Claude).

**Status:** design and planning. Nothing is built yet.

## Docs
- [Phase 1 functionality](functionality_overview.md)
- [Technical design](docs/plans/2026-12-07-technical-design.md): stack (Next.js, FastAPI + LangGraph, Postgres), graph, human-in-the-loop, API, deployment
- [Plan 1: graph package + CLI](docs/plans/2026-12-07-plan-1-graph-package.md)
- [UI design](docs/design/DESIGN.md)
- [`models.json` field guide](docs/models-json.md)

## Licence
[MIT](LICENSE)

## Maintainer
Nick Dimitrov · snoop088@gmail.com
