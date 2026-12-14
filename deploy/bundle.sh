#!/usr/bin/env bash
# Pack everything the server needs that is not in git, for Claude Code on the server.
#
#   deploy/bundle.sh
#
# Asks for the model server URL as the SERVER reaches it, then writes
# ~/blog-agent-bundle-YYYY-MM-DD.tar.gz with:
#   DEPLOY_AGENT.md   what Claude does on the server (read it first)
#   .env              this Mac's .env, with LOCAL_LLM_URL and BACKUP_DIR set for the server
#   models.json       deploy/models.json, as is
#   blog_samples/     the tone samples
#   db.dump           this Mac's database (articles, chats, spend)
# The archive holds your API keys: copy it to the server, then delete it.
set -euo pipefail
umask 077

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
die() { echo "bundle.sh: $*" >&2; exit 1; }

[[ -f .env ]] || die ".env is missing"
[[ -f deploy/models.json ]] || die "deploy/models.json is missing"
[[ -d blog_samples ]] || die "blog_samples/ is missing"

current="$(sed -n 's/^LOCAL_LLM_URL=//p' .env | tail -n 1)"
read -r -p "Model server URL as the server reaches it (ends in /v1) [$current]: " url
url="${url:-$current}"
[[ "$url" == */v1 ]] || die "the URL must end in /v1"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
b="$work/blog-agent-bundle"
mkdir "$b"

cp deploy/DEPLOY_AGENT.md "$b/"
cp deploy/models.json "$b/models.json"
COPYFILE_DISABLE=1 cp -R blog_samples "$b/blog_samples"
grep -v -e '^LOCAL_LLM_URL=' -e '^BACKUP_DIR=' .env > "$b/.env"
printf 'LOCAL_LLM_URL=%s\nBACKUP_DIR=/var/backups/blog-writer-2026\n' "$url" >> "$b/.env"

deploy/compose.sh up -d --wait db >/dev/null
deploy/compose.sh exec -T db pg_dump -U blog -Fc blog > "$b/db.dump" \
  || die "pg_dump failed"
[[ -s "$b/db.dump" ]] || die "pg_dump wrote nothing"

out="$HOME/blog-agent-bundle-$(date +%F).tar.gz"
COPYFILE_DISABLE=1 tar -czf "$out" -C "$work" blog-agent-bundle
echo "bundle.sh: wrote $out"
echo "Copy it to the server's /tmp, then in Claude Code on the server say:"
echo "  Follow /tmp/blog-agent-bundle/DEPLOY_AGENT.md  (after: tar -xzf /tmp/$(basename "$out") -C /tmp)"
