# Deploying the Blog Agent

The app runs as three containers on one Docker host: `db` (Postgres), `api` (FastAPI and the LangGraph run manager) and `web` (the Next.js UI). A reverse proxy on the same host sends `/api/*` to the api and everything else to the web UI. Images are built on the host from this repository; there is no image registry.

Placeholders below: `<install dir>` (where you clone the repo), `<backup dir>` (where backups go), `blog.example.internal` (your site's name).

## 1. Requirements

- Docker with the compose plugin (v2).
- Outbound access from the host to your model server (`LOCAL_LLM_URL`), Tavily, the crawl relay, and any cloud model you enable.
- A reverse proxy container on the host that can join a Docker network. The repo ships a Caddy site block (`deploy/Caddyfile.snippet`); any proxy that does the same routing works.

## 2. First install

```sh
git clone <repository URL> <install dir>
cd <install dir>
cp .env.example .env               # then fill it in, see below
cp deploy/models.example.json deploy/models.json   # then edit
mkdir -p blog_samples/<company>    # tone samples, one folder per company
docker network create proxy        # once per host, shared with the proxy
deploy/compose.sh up -d --build
deploy/compose.sh ps               # api turns "healthy" within a minute
```

**`.env`:** every variable is described in `.env.example`. For a server:
- **`POSTGRES_PASSWORD`:** must be URL-safe, because it goes into the database URL. Generate it with `openssl rand -hex 24`.
- **`DATABASE_URL`, `MODELS_FILE`, `TONE_SAMPLES_DIR`:** the compose file sets these for the containers, so the values in `.env` only matter when you run the API outside Docker.
- **`BACKUP_DIR`:** the backup folder (section 6).
- **`MONTHLY_SPEND_CAP_USD`:** optional, but recommended when cloud models are enabled.

**`deploy/models.json`:** see `docs/models-json.md`. If you move articles from another install (section 4), keep every model id those articles use.

**Tone samples:** `blog_samples/<company>/*.md`. The folder names are the companies offered in the UI.

`.env`, `deploy/models.json` and `blog_samples/` are git-ignored and are never copied into an image. They are read at runtime. The api runs as an unprivileged user (uid 10001), so `deploy/models.json` and `blog_samples/` must be readable by others (the defaults from `git clone`, `cp` or `scp`, 0644 files and 0755 folders, are fine). A file you created as 0600 stops the api at startup.

**Bedrock inside the container:** the AWS profile and CLI login on a workstation are not available in the container. Set `AWS_BEARER_TOKEN_BEDROCK` (or the access-key pair) in `.env` if a Bedrock model is enabled.

**`$` in `.env` values:** compose treats `$` as the start of a variable in `.env`. Write a literal `$` in a key as `$$`.

Use either the containers or a native API (`uv run uvicorn …`) against one database, never both at once. The API marks runs it does not own as interrupted when it starts.

## 3. Reverse proxy

1. Put the proxy container on the `proxy` network (add `proxy` as an external network to the proxy's compose service), then recreate the proxy.
2. Add the site block from `deploy/Caddyfile.snippet`: import it, or paste it. Set:
   - `BLOG_SITE_ADDRESS`: e.g. `http://blog.example.internal`.
   - `BLOG_ALLOWED_IPS`: the client ranges allowed in, e.g. your LAN's CIDR, or `private_ranges`.

   Everyone else gets 403.
3. Point the site name at the host in your local DNS.
4. **Check once from outside the allowed range** (for example from a phone on mobile data, if the proxy is reachable from the internet) that you get 403. Some routers and Docker setups rewrite client addresses. Then the proxy sees a private address for everyone, and the allow-list lets everything in. The proxy's access log shows the address it sees.

The api and web containers publish no ports. The only way in is through the proxy. The live progress view uses server-sent events: the snippet sets `flush_interval -1` so they arrive unbuffered. Keep that if you write your own proxy config.

## 4. Moving articles from another install

The database holds everything: articles, chats, spend and the saved run state, so moved articles can still be edited.

1. **On the source:**

   ```sh
   BACKUP_DIR=<some folder> deploy/backup.sh
   ```

2. **Copy** `<date>-db.dump` to the new host.
3. **On the target** (after section 2):

   ```sh
   deploy/restore.sh <date>-db.dump
   ```

   It asks you to confirm and reads the whole file first: an incomplete copy is refused before anything changes. It then stops the api, loads the dump in one transaction (all or nothing) and starts the api again. Use a dump from the same or an older revision of the code.

**Conditions:**
- Both installs run the same LangGraph version. It is pinned exactly in `backend/pyproject.toml`, so the same git revision is enough.
- The target's `models.json` has every model id the moved articles use.

## 5. Updates

```sh
cd <install dir>
git pull
deploy/compose.sh up -d --build
```

Database migrations run when the api starts. An article that was running during the restart shows "Interrupted by a server restart". Press Retry to carry on from its last checkpoint.

## 6. Backups

`deploy/backup.sh` writes two files per run into `BACKUP_DIR`:

| File | Contents |
|---|---|
| `YYYY-MM-DD-db.dump` | The whole database (`pg_dump -Fc`) |
| `YYYY-MM-DD-config.tar.gz` | `.env`, `deploy/models.json`, `blog_samples/` |

- **Retention:** it keeps the newest **8** of each kind and deletes older ones. Weekly runs therefore keep about two months.
- **Failures:** it stops with an error, and deletes nothing, if `BACKUP_DIR` is unset or missing (e.g. a drive that isn't mounted) or the dump fails.
- **Permissions:** files are readable by their owner only, because the config archive contains `.env` with API keys.

Create the folder, then schedule it weekly with the host's cron (`crontab -e` as a user that may run docker):

```sh
mkdir -p <backup dir> && chmod 700 <backup dir>
# Sunday 03:00
0 3 * * 0 <install dir>/deploy/backup.sh >> <backup dir>/backup.log 2>&1
```

`BACKUP_DIR` must be an absolute path. To move backups to another drive later, mount it, create a folder **on** the drive (e.g. `<mount point>/blog-agent`, `chmod 700`) and set `BACKUP_DIR` to that folder, not the mount point itself. If the drive is ever not mounted, the folder is missing and the backup stops with an error. If you pointed it at the mount point, it would write to the empty mount point on the system disk instead.

## 7. Restore

- **Database:** `deploy/restore.sh <date>-db.dump`. This replaces all data; it asks first.
- **Config:** extract what you need by hand, e.g. `tar -xzf <date>-config.tar.gz -C <install dir> deploy/models.json`.

## 8. Local full-stack check

On a development machine, the same stack plus a small Caddy using `deploy/Caddyfile.snippet`:

```sh
docker network create proxy 2>/dev/null   # once
deploy/local-test.sh up       # build and start → http://localhost:8088
deploy/local-test.sh status   # what is running
deploy/local-test.sh logs     # follow the api's log
deploy/local-test.sh down     # stop api, web and caddy; the database keeps running
```

It uses the same database as a native API (`uv run uvicorn` on :8000), so `up` refuses while the native API runs. Stop that first. Use the native API and `pnpm dev` for coding, and this only to test the deployment setup.

`BLOG_ALLOWED_IPS=203.0.113.0/24 deploy/compose.sh --profile local up -d caddy` shows the 403 a client outside the allowed range gets.
