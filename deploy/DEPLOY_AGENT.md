# Deploy the Blog Agent on this server (instructions for Claude Code)

You are on a Linux Docker host. The owner made this bundle on the dev Mac with `deploy/bundle.sh`. Install or update the Blog Agent, test it, and report back. Work in the order below. Stop and ask the owner only where a step says so.

The bundle (`/tmp/blog-agent-bundle/`) holds: `.env`, `models.json`, `blog_samples/`, `db.dump`, and this file. `.env` contains API keys: never print its values, and delete the bundle at the end.

The owner's Caddy (in another compose stack) serves the site and the owner sets up the DNS name. **Don't touch any other stack or the Caddy config.** This app publishes no ports. Its containers join the shared Docker network `proxy` as `blog-agent-api:8000` and `blog-agent-web:3000`.

## 1. Check the host

```sh
docker compose version     # v2 needed
git --version
docker network inspect proxy >/dev/null 2>&1 && echo "proxy network exists" || echo "proxy network missing"
```

If the `proxy` network is missing, create it (`docker network create proxy`) and tell the owner their Caddy container must join it. That change is theirs to make.

## 2. Code in /opt/blog-writer-2026

First install (`/opt/blog-writer-2026` doesn't exist):

```sh
sudo mkdir -p /opt/blog-writer-2026 /var/backups/blog-writer-2026
sudo chown "$USER": /opt/blog-writer-2026 /var/backups/blog-writer-2026
chmod 700 /var/backups/blog-writer-2026
git clone https://github.com/Chromeye/blog-writer-2026.git /opt/blog-writer-2026
```

Update (it exists): `cd /opt/blog-writer-2026 && git pull`

## 3. Put the bundle's files in place

```sh
cd /opt/blog-writer-2026
install -m 600 /tmp/blog-agent-bundle/.env .env
install -m 644 /tmp/blog-agent-bundle/models.json deploy/models.json
rm -rf blog_samples && cp -R /tmp/blog-agent-bundle/blog_samples blog_samples
chmod -R u=rwX,go=rX blog_samples
```

The api runs as uid 10001: `models.json` and `blog_samples/` must stay readable by others (as set above).

## 4. Build and start

```sh
deploy/compose.sh up -d --build --wait
deploy/compose.sh ps          # db, api, web running; api "healthy"
```

If api isn't healthy: `deploy/compose.sh logs api | tail -50`. A `models.json` or `.env` problem is named there.

## 5. Load the articles: first install only

**First install:** `deploy/restore.sh --yes /tmp/blog-agent-bundle/db.dump`

**Update of an existing install:** don't restore. It would replace the server's articles with the Mac's. Ask the owner first, and only restore if they say so explicitly.

## 6. Test

Run these from a throwaway container on the `proxy` network, the way Caddy reaches the app:

```sh
c="docker run --rm --network proxy curlimages/curl -fsS"
$c http://blog-agent-api:8000/api/health        # {"status":"ok"}
$c http://blog-agent-api:8000/api/companies     # the company folders from blog_samples
$c http://blog-agent-api:8000/api/models        # the models from models.json
$c http://blog-agent-api:8000/api/articles | head -c 300   # after a restore: the Mac's articles
$c -o /dev/null -w '%{http_code}\n' http://blog-agent-web:3000/   # 200
```

Check that the local model server is reachable from the api container (prints the server's model list):

```sh
deploy/compose.sh exec -T api python -c "import os,urllib.request;print(urllib.request.urlopen(os.environ['LOCAL_LLM_URL']+'/models',timeout=10).read()[:300])"
```

If that fails, tell the owner the server can't reach `LOCAL_LLM_URL`. Don't change network or firewall settings.

## 7. Weekly backup

```sh
deploy/backup.sh               # writes a db dump + config archive to /var/backups/blog-writer-2026
( crontab -l 2>/dev/null | grep -v 'deploy/backup.sh'; \
  echo '0 3 * * 0 /opt/blog-writer-2026/deploy/backup.sh >> /var/backups/blog-writer-2026/backup.log 2>&1' ) | crontab -
```

## 8. Clean up

```sh
rm -rf /tmp/blog-agent-bundle /tmp/blog-agent-bundle-*.tar.gz
```

## 9. Report to the owner

Tell them what passed and what failed. On a first install, also give them this block to add to their Caddyfile, with their domain in place of `blog.example.com`. Their Caddy must be on the `proxy` network. The `remote_ip` line lets only LAN clients in (everyone else gets 403). Keep it if their Caddy is reachable from the internet.

```
http://blog.example.com {
	@outside not remote_ip private_ranges
	handle @outside {
		respond 403
	}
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

`flush_interval -1` is required: the live progress view uses server-sent events. After they reload Caddy and add the DNS name, check `curl -fsS http://<their domain>/api/health` from this host.
