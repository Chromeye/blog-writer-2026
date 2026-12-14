# Plan 4b — Deployment: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the whole app (Postgres, API, web UI) with Docker Compose on any Docker host behind a reverse proxy. Test it first as a full local stack with a small Caddy, then add weekly backups, a restore that also moves existing articles to a new host, and a runbook.

**Architecture:**
- **Images:** one image each for the api (`backend/Dockerfile`, Python 3.12 + uv) and the web UI (`frontend/Dockerfile`, Node 24 + pnpm 11, Next standalone). Both are built on the host by `docker compose build`.
- **`deploy/docker-compose.yml`:** runs `db`, `api` and `web`. `api` and `web` join the external `proxy` network so a reverse proxy can reach them. The `local` profile adds a Caddy on `127.0.0.1:8088` that uses the same `deploy/Caddyfile.snippet` a production proxy would.
- **Wrapper:** `deploy/compose.sh` runs every compose command with the repo-root `.env`.
- **Backups:** `deploy/backup.sh` writes dated database and config backups and keeps the newest 8 of each. `deploy/restore.sh` loads a dump. The same dump/restore moves the dev articles to the production host.

**Tech Stack:** Docker Compose v2, Postgres 17, uv, Node 24 LTS, pnpm 11, Caddy 2, bash.

**Spec:** `docs/plans/2026-12-07-technical-design.md` §12a and §12. The 2026-12-14 decisions in `CLAUDE.md` amend it ("Plan 4 decisions", "API protection"). Where they differ, `CLAUDE.md` wins.

## Global Constraints

- **Public repo:** no hostnames, IPs, install paths of our office, or descriptions of our network in committed files. Use placeholders (`blog.example.internal`, `<install dir>`, `<backup dir>`). The real values go in `CLAUDE.local.md` / `.env`.
- **Deployment flow:** `git clone` on the host, `docker compose build` on the host, no image registry.
- **api command:** must contain `--workers 1 --timeout-graceful-shutdown 3`.
- **api environment:** `APP_ENV=prod`.
- **Ports:** the api publishes no port. Neither does `web`. Only the local-profile Caddy publishes, on `127.0.0.1:8088`. `db` keeps `127.0.0.1:5433`.
- **Web build:** `NEXT_PUBLIC_API_BASE` is empty, so the browser uses same-origin `/api`.
- **pnpm version:** pnpm 11 per `packageManager` in `frontend/package.json`, with `--frozen-lockfile`.
- **`proxy` network:** `external: true`, created once per host with `docker network create proxy`.
- **Secrets:** `.env`, `deploy/models.json` and `blog_samples/` never enter an image. They are excluded by `.dockerignore` and mounted read-only at runtime: models at `/config/models.json`, tone samples at `/config/tone`.
- **Backups:**
  - Location: `BACKUP_DIR` (set in `.env` or the environment; required, and the folder must already exist).
  - File names: `YYYY-MM-DD-db.dump` (`pg_dump -Fc`) and `YYYY-MM-DD-config.tar.gz` (`.env`, `deploy/models.json`, `blog_samples/`).
  - Retention: keep the newest **8** of each kind.
  - Permissions: files are `0600` and the folder `0700`.
  - Schedule: weekly, from host cron.
- **Postgres password:** must be URL-safe, because it is inserted into `DATABASE_URL`. The runbook generates it with `openssl rand -hex 24`.
- **Tests:** shell behaviour is tested with pytest in `backend/tests/deploy/`. Dockerfiles, compose and Caddy config are infrastructure: each task proves them with the verification commands given, in place of unit tests.
- **Dev workflow:** the native API and `pnpm dev` keep working unchanged. README commands switch to `deploy/compose.sh`.

## Review Focus

1. **SSE through Caddy:** the event stream must arrive unbuffered and stay open past a minute (pings every 15 s). Verified in Task 4.
2. **`docker compose stop`/`restart api` during a run:** the API must shut down within seconds. The article ends "Interrupted by a server restart" and Retry carries on. Verified in Task 7.
3. **Backup when `db` is down, or `BACKUP_DIR` is missing (an unmounted drive):** the script exits non-zero, leaves no empty or partial file, and deletes nothing. Tests in Task 5.
4. **Restore onto a database the api already migrated:** it must succeed (`--clean --if-exists`), not clash. Verified in Task 5 on a throwaway compose project, never the dev database.
5. **A request from an address outside the allowed range:** 403 for both `/` and `/api/*`. Verified in Task 4.

---

### Task 1: API image

**Files:**
- Create: `backend/Dockerfile`, `backend/.dockerignore`

**Interfaces:**
- Produces: an image whose default command is `uvicorn blog_agent.api.app:app --host 0.0.0.0 --port 8000 --workers 1 --timeout-graceful-shutdown 3`, working directory `/app/backend`, running as a non-root user.

- [ ] **Step 1: Write `backend/Dockerfile`.**
  - Base: `python:3.12-slim` (pin the current patch tag).
  - Copy `uv` from `ghcr.io/astral-sh/uv:<pinned version>`.
  - Build: copy `pyproject.toml` and `uv.lock` first, then run `uv sync --frozen --no-dev --no-install-project` (layer cache), then copy `src/` and run `uv sync --frozen --no-dev`.
    - Keep the source at `/app/backend/src`, so `config.REPO_ROOT` resolves to `/app`. No `.env` is there; the settings come from the environment.
  - Runtime: `ENV PATH=/app/backend/.venv/bin:$PATH`, `PYTHONUNBUFFERED=1`; a `USER` other than root; `EXPOSE 8000`; the CMD above.
- [ ] **Step 2: Write `backend/.dockerignore`:** `.venv`, `__pycache__`, `.pytest_cache`, `.ruff_cache`, `tests`, `*.pyc`.
- [ ] **Step 3: Verify the build.** Run `docker build -t blog-agent-api backend`. Expected: it builds.
- [ ] **Step 4: Verify the image.**
  - Run `docker run --rm blog-agent-api python -c "import blog_agent.api.app, blog_agent.config as c; print(c.REPO_ROOT)"`. Expected: prints `/app`.
  - Run `docker run --rm blog-agent-api whoami`. Expected: not `root`.
- [ ] **Step 5: Commit**: `build: api Docker image`.

### Task 2: Web image

**Files:**
- Create: `frontend/Dockerfile`, `frontend/.dockerignore`

**Interfaces:**
- Produces: an image running `node server.js` (Next standalone) on `0.0.0.0:3000`, as a non-root user.

- [ ] **Step 1: Read** `node_modules/next/dist/docs/` on standalone output and self-hosting (`frontend/AGENTS.md`: this Next version differs from older ones).
- [ ] **Step 2: Write `frontend/Dockerfile`**, multi-stage, base `node:24-alpine` (pinned):
  - deps: `corepack enable`, copy `package.json`, `pnpm-lock.yaml`, `pnpm-workspace.yaml`, then `pnpm install --frozen-lockfile`.
  - build: copy the source; `ENV NEXT_PUBLIC_API_BASE=` (empty) and `NEXT_TELEMETRY_DISABLED=1`; run `pnpm build`.
  - run: copy `.next/standalone`, `.next/static` → `.next/static`, and `public`; set `ENV PORT=3000 HOSTNAME=0.0.0.0`; a non-root user; `CMD ["node", "server.js"]`.
- [ ] **Step 3: Write `frontend/.dockerignore`:** `node_modules`, `.next`, `.env*` (this keeps `.env.development` with `localhost:8000` out of the build), `*.tsbuildinfo`, `coverage`.
- [ ] **Step 4: Verify the build.** Run `docker build -t blog-agent-web frontend`. Expected: it builds.
- [ ] **Step 5: Verify the page.** Run `docker run --rm -d -p 127.0.0.1:3999:3000 --name web-check blog-agent-web && sleep 3 && curl -s -o /dev/null -w "%{http_code}" localhost:3999/ ; docker stop web-check`. Expected: `200`.
- [ ] **Step 6: Verify no dev API address is baked in.** Run `docker run --rm blog-agent-web sh -c "grep -rl 'localhost:8000' .next || true"`. Expected: no output.
- [ ] **Step 7: Commit**: `build: web Docker image`.

### Task 3: Compose services and the wrapper

**Files:**
- Modify: `deploy/docker-compose.yml`
- Create: `deploy/compose.sh` (executable)
- Modify: `.env.example` (add `BACKUP_DIR=` with a comment), `README.md` (dev commands use `deploy/compose.sh`)

**Interfaces:**
- Produces:
  - `deploy/compose.sh <compose args…>` runs `docker compose --env-file <repo>/.env -f <repo>/deploy/docker-compose.yml "$@"` from any working directory.
  - The services are named `db`, `api` and `web`, with aliases `blog-agent-api:8000` and `blog-agent-web:3000` on `proxy`.

- [ ] **Step 1: Write `deploy/compose.sh`.**
  - It resolves the repo root from its own location and fails with a clear message if `<repo>/.env` is missing.
  - The `--env-file` is what lets compose interpolate `${POSTGRES_PASSWORD}`; the comment in the current compose explains why it can't do so otherwise.
- [ ] **Step 2: Extend `deploy/docker-compose.yml`.** Keep `db` as is and add `depends_on`-ready health. Add:
  - `api`:
    - `build: ../backend`, `env_file: ../.env`.
    - `environment` overrides: `APP_ENV: prod`, `DATABASE_URL: postgresql://blog:${POSTGRES_PASSWORD}@db:5432/blog`, `MODELS_FILE: /config/models.json`, `TONE_SAMPLES_DIR: /config/tone`.
    - `volumes`: `./models.json:/config/models.json:ro`, `../blog_samples:/config/tone:ro`.
    - `depends_on: db: condition: service_healthy`.
    - healthcheck: `python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/api/health')"`.
    - `stop_grace_period: 15s`.
    - networks `default` + `proxy` (alias `blog-agent-api`).
  - `web`:
    - `build: ../frontend`.
    - networks `proxy` (alias `blog-agent-web`).
  - Both get `restart: unless-stopped` and the same json-file log limits as `db` (10m × 3).
  - `networks: proxy: external: true`.
- [ ] **Step 3: Update `.env.example` and README.**
  - `.env.example`: `# Folder for weekly backups (must exist; e.g. a mounted drive). Used by deploy/backup.sh.` then `BACKUP_DIR=`.
  - README dev block: `deploy/compose.sh up -d db`. Add a "Run the full stack" line pointing to `docs/deploy.md`.
- [ ] **Step 4: Verify.**
  - Run `docker network create proxy 2>/dev/null; deploy/compose.sh up -d --build && deploy/compose.sh ps`. Expected: `db`, `api` and `web` are running, and `api` is `healthy` within 60 s.
  - Run `deploy/compose.sh exec api python -c "import urllib.request;print(urllib.request.urlopen('http://localhost:8000/api/models').read()[:80])"`. Expected: the models JSON.
  - Run `deploy/compose.sh config --quiet`. Expected: exit 0.
- [ ] **Step 5: Verify the dev workflow is unchanged.** Run `deploy/compose.sh stop api web`; the native `uv run uvicorn …` on :8000 and `pnpm dev` still work against `db`.
- [ ] **Step 6: Commit**: `build: api and web services in compose; compose wrapper`.

### Task 4: Proxy config and the local full-stack profile

**Files:**
- Create: `deploy/Caddyfile.snippet`, `deploy/Caddyfile.local`
- Modify: `deploy/docker-compose.yml` (service `caddy`, `profiles: [local]`)

**Interfaces:**
- Consumes: the aliases `blog-agent-api:8000` and `blog-agent-web:3000` from Task 3.
- Produces: `deploy/Caddyfile.snippet`, one site block driven by two variables:
  - `{$BLOG_SITE_ADDRESS}` (example `http://blog.example.internal`)
  - `{$BLOG_ALLOWED_IPS}` (example `private_ranges`; space-separated CIDRs allowed)

  It must be valid on Caddy 2.7 and later.

- [ ] **Step 1: Write `deploy/Caddyfile.snippet`:**

  ```
  {$BLOG_SITE_ADDRESS} {
      @outside not remote_ip {$BLOG_ALLOWED_IPS}
      respond @outside 403
      handle /api/* {
          reverse_proxy blog-agent-api:8000 {
              flush_interval -1
          }
      }
      handle {
          reverse_proxy blog-agent-web:3000
      }
  }
  ```

  Add a comment header on how a production proxy uses it: import it, or paste it with real values. Real values never go in this repo.
- [ ] **Step 2: Write `deploy/Caddyfile.local`:** `{ admin off }` followed by `import /etc/caddy/Caddyfile.snippet`.
- [ ] **Step 3: Add the `caddy` service.**
  - Image: `caddy:2-alpine`, pinned to a current 2.x tag.
  - `profiles: [local]`.
  - Ports: `127.0.0.1:8088:8088`.
  - Environment: `BLOG_SITE_ADDRESS=:8088` and `BLOG_ALLOWED_IPS=${BLOG_ALLOWED_IPS:-private_ranges}`.
  - Mounts: both files read-only.
  - Networks: `proxy`.
- [ ] **Step 4: Verify the config.** Run `deploy/compose.sh --profile local run --rm caddy caddy validate --config /etc/caddy/Caddyfile.local --adapter caddyfile`. Expected: `Valid configuration`.
- [ ] **Step 5: Verify routing.** Run `deploy/compose.sh --profile local up -d --build`, then `curl -s localhost:8088/api/health` and `curl -s -o /dev/null -w "%{http_code}" localhost:8088/`. Expected: `{"status":"ok"}` and `200`.
- [ ] **Step 6: Verify SSE (Review Focus 1).**
  - Pick an article id from `curl -s localhost:8088/api/articles`.
  - Run `curl -sN --max-time 40 localhost:8088/api/articles/<id>/events`.
  - Expected: `event: snapshot` arrives at once, and at least two `: ping` lines arrive before the timeout.
- [ ] **Step 7: Verify the 403 (Review Focus 5).** Run `BLOG_ALLOWED_IPS=203.0.113.0/24 deploy/compose.sh --profile local up -d caddy`, then curl `/` and `/api/health` on :8088. Expected: `403` for both. Restore with `deploy/compose.sh --profile local up -d caddy`.
- [ ] **Step 8: Commit**: `build: proxy snippet and local full-stack profile`.

### Task 5: Backup and restore scripts

**Files:**
- Create: `deploy/backup.sh`, `deploy/restore.sh` (both executable)
- Test: `backend/tests/deploy/test_backup_script.py`

**Interfaces:**
- Produces:
  - `deploy/backup.sh`, with no arguments:
    - `BACKUP_DIR` comes from the environment, or else from `<repo>/.env`.
    - `COMPOSE` defaults to `<repo>/deploy/compose.sh` and can be overridden for tests, as can `BLOG_AGENT_ROOT` (defaults to the repo root).
    - Exit 0 on success. Non-zero, with a message, otherwise.
  - `deploy/restore.sh <dump file>`:
    1. Stops `api`.
    2. Runs `pg_restore --clean --if-exists --no-owner -U blog -d blog` inside `db` (dump on stdin).
    3. Starts `api`.

- [ ] **Step 1: Write the failing tests.**
  - Each test builds a fake root in `tmp_path`: `.env` with `BACKUP_DIR=`, `deploy/models.json`, `blog_samples/a/x.md`.
  - Each test points `COMPOSE` at a stub script that `cat`s a fixed `DUMP-BYTES` for `exec -T db pg_dump …`, and exits 1 when the test sets `STUB_FAIL=1`.
  - Tests:
    - `test_writes_dated_db_and_config`: one run makes `<today>-db.dump` (content `DUMP-BYTES`) and `<today>-config.tar.gz`. The tar lists `.env`, `deploy/models.json` and `blog_samples/a/x.md`. File modes are `0600` and the folder is `0700`.
    - `test_keeps_newest_eight_of_each`: pre-create 10 dated pairs (oldest first), run, and assert exactly 8 `*-db.dump` and 8 `*-config.tar.gz` remain, the newest ones, including today's.
    - `test_missing_backup_dir_fails_and_writes_nothing`: `BACKUP_DIR` points at a path that does not exist → exit ≠ 0, the message names the folder, and nothing is created.
    - `test_dump_failure_leaves_no_file_and_prunes_nothing`: `STUB_FAIL=1` with 10 pre-existing pairs → exit ≠ 0, no file for today, and all 10 pairs are still there.
    - `test_backup_dir_from_env_file`: `BACKUP_DIR` only in the fake `.env` → it is used.
- [ ] **Step 2: Run** `cd backend && uv run pytest tests/deploy -q`. Expected: FAIL (script missing).
- [ ] **Step 3: Implement `deploy/backup.sh`.**
  - `set -euo pipefail`; `umask 077`.
  - Dump to `<name>.partial`, check it is non-empty, then `mv` it.
  - Tar the config the same way.
  - Prune only after both succeed: `ls -1t` per kind, then `tail -n +9`, then delete.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Implement `deploy/restore.sh`.** It refuses without a readable file argument and asks `Type the word restore to continue:` unless `--yes` is given.
- [ ] **Step 6: Verify both scripts for real (Review Focus 4), on a throwaway project; never the dev database.**
  - Run `BACKUP_DIR=$(mktemp -d) deploy/backup.sh` against the running stack. Expected: two files.
  - Then `COMPOSE_PROJECT_NAME=blog-agent-restorecheck deploy/compose.sh up -d db api`, then `COMPOSE_PROJECT_NAME=blog-agent-restorecheck deploy/restore.sh --yes <that dump>`, then `curl` that project's `/api/articles` through `deploy/compose.sh exec api`.
    - Expected: the same article count as dev, after the api had already migrated that database.
  - Then `COMPOSE_PROJECT_NAME=blog-agent-restorecheck deploy/compose.sh down -v`.
  - **Ruling if needed:** if the `proxy` aliases clash between the two projects, run this check with `web` stopped and note it.
- [ ] **Step 7: Commit**: `build: weekly backup with 8-copy retention; restore script`.

### Task 6: Runbook

**Files:**
- Create: `docs/deploy.md`
- Modify: `README.md` (Docs list), `docs/api.md` (Security paragraph: point to `docs/deploy.md` and stay generic)

- [ ] **Step 1: Write `docs/deploy.md`.** It is generic, with placeholders only (`<install dir>`, `<backup dir>`, `blog.example.internal`). Sections:
  1. **Requirements:** Docker with compose v2; outbound access to the model server, Tavily, the crawl relay and any cloud model.
  2. **First install:**
     - `git clone` into `<install dir>`.
     - Copy in `.env` (from `.env.example`; `POSTGRES_PASSWORD` via `openssl rand -hex 24`; `BACKUP_DIR`; optionally `MONTHLY_SPEND_CAP_USD`), `deploy/models.json` (same model ids as the source database if articles are moved), and `blog_samples/<company>/`.
     - `docker network create proxy`.
     - `deploy/compose.sh up -d --build`.
  3. **Reverse proxy:**
     - Join the proxy to the `proxy` network.
     - Add `deploy/Caddyfile.snippet` with your site address and allowed ranges.
     - Check once, from outside the allowed range, that the proxy sees real client addresses (some routers and Docker setups rewrite them; then the allow-list lets everything in).
  4. **Moving articles from another install:**
     - On the source: `BACKUP_DIR=<dir> deploy/backup.sh`.
     - Copy `<date>-db.dump` across.
     - On the target: `deploy/restore.sh <dump>`.
     - Model ids must exist in the target's `models.json`, and the LangGraph pin must be the same.
  5. **Updates:** `git pull && deploy/compose.sh up -d --build`. A running article ends "Interrupted by a server restart"; use Retry.
  6. **Backups:**
     - Cron line example: `0 3 * * 0 <install dir>/deploy/backup.sh >> <backup dir>/backup.log 2>&1`.
     - What is kept: 8 dated copies of each kind.
     - `chmod 700` the folder, because the config archive holds `.env`.
     - Moving to another drive later means changing `BACKUP_DIR` only.
  7. **Restore:** `deploy/restore.sh <dump>`; config from the tar by hand.
  8. **Local full-stack check:** `deploy/compose.sh --profile local up -d --build` → `http://localhost:8088`.
- [ ] **Step 2: Check for private details.** Run `grep -rniE '192\.168|10\.[0-9]+\.[0-9]+\.[0-9]+' docs/deploy.md deploy README.md`, then grep the same files for each private term listed in `CLAUDE.local.md`. Expected: no output.
- [ ] **Step 3: Commit**: `docs: deployment runbook`.

### Task 7: Full-stack acceptance on the Mac, and docs

**Files:**
- Modify: `CLAUDE.md` (Status / Next steps: Plan 4b built; build notes for the office move)

- [ ] **Step 1: Verify a restart mid-run (Review Focus 2).**
  - Through `http://localhost:8088`, start an article with the local model.
  - While it researches, run `time deploy/compose.sh restart api`. Expected: restart under 20 s.
  - The article shows "Interrupted by a server restart". Retry continues to the plan question.
- [ ] **Step 2: Run the full checks.** `cd backend && uv run pytest -m "not live" -q` and `cd frontend && pnpm test && pnpm typecheck && pnpm lint`. Expected: all pass.
- [ ] **Step 3: Owner acceptance (manual).** The owner uses `http://localhost:8088` for a normal article end to end, including the live progress and the chat.
- [ ] **Step 4: Update `CLAUDE.md`** and commit: `docs: record Plan 4b`.
