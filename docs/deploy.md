# Dev and deploy

There are two workflows: **dev on the Mac**, and **deploy on the Linux server**.

## 1. Dev on the Mac

Three terminals:

```sh
deploy/compose.sh up -d db                       # Postgres in Docker
cd backend && uv run uvicorn blog_agent.api.app:app --reload --port 8000 --workers 1 --timeout-graceful-shutdown 3
cd frontend && pnpm dev                          # http://localhost:3000
```

Config: `.env`, `deploy/models.json` and `blog_samples/<company>/*.md`, all in the repo folder and git-ignored.

## 2. Deploy on the server

The server runs db, api and web in Docker under `/opt/blog-writer-2026`. The api and web containers join the server's shared `proxy` network. The server's own Caddy serves them under your domain.

**On the Mac:**

```sh
deploy/bundle.sh          # asks for the model server URL as the server sees it
scp ~/blog-agent-bundle-*.tar.gz <server>:/tmp/ && rm ~/blog-agent-bundle-*.tar.gz
```

**On the server**, in Claude Code:

```sh
tar -xzf /tmp/blog-agent-bundle-*.tar.gz -C /tmp
```

> Follow /tmp/blog-agent-bundle/DEPLOY_AGENT.md

Claude installs or updates the app, loads your articles (first install only), tests it, sets up the weekly backup, and gives you the Caddy block to add for your domain.

The bundle carries your `.env`, `models.json`, tone samples and database. Make a new one whenever you change any of them. For a code change only, on the server: `cd /opt/blog-writer-2026 && git pull && deploy/compose.sh up -d --build`.

## Models

They're in `deploy/models.json` (every field: `docs/models-json.md`). To add one, copy an entry, change `id`, `label` and `model`, and put its key in `.env` under the name in `api_key_env`: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or `AWS_BEARER_TOKEN_BEDROCK`. On the Mac, restart uvicorn; then deploy as above.
