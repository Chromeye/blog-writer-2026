#!/usr/bin/env bash
# Load a database dump made by deploy/backup.sh into this install's database.
# Also the way to move articles from one install to another.
#
#   deploy/restore.sh [--yes] <YYYY-MM-DD-db.dump>
#
# Replaces everything in the database (articles, chats, spend, checkpoints) with the
# dump's contents, in one transaction (all or nothing). Checks the file first, then
# stops the api and starts it again after. Works on a fresh database and on one the
# api has already set up (--clean --if-exists). Use a dump from the same or an older
# revision of this code.
# The models in models.json must include every model id the restored articles use.
# The config archive (.env, models.json, tone samples) is restored by hand: tar -xzf.
set -euo pipefail

root="${BLOG_AGENT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
compose="${COMPOSE:-$root/deploy/compose.sh}"

die() {
  echo "restore.sh: $*" >&2
  exit 1
}

yes=0
if [[ "${1:-}" == "--yes" ]]; then
  yes=1
  shift
fi
dump="${1:-}"
[[ -n "$dump" ]] || die "usage: deploy/restore.sh [--yes] <YYYY-MM-DD-db.dump>"
[[ -r "$dump" ]] || die "cannot read $dump"

if [[ $yes -ne 1 ]]; then
  echo "This replaces ALL data in the Blog Agent database with $dump."
  read -r -p "Type the word restore to continue: " answer
  [[ "$answer" == "restore" ]] || die "not restored"
fi

"$compose" up -d --wait db
# Read the whole dump first (convert it to SQL and discard it; `--list` alone reads
# only the table of contents and passes a truncated file): a damaged file is refused
# while the api still runs and the database is untouched.
"$compose" exec -T db pg_restore -f /dev/null < "$dump" \
  || die "$dump is not a readable dump (incomplete copy?); nothing was changed"
"$compose" stop api
# One transaction: if anything fails, the database stays as it was.
"$compose" exec -T db pg_restore --clean --if-exists --no-owner --single-transaction \
  --exit-on-error -U blog -d blog < "$dump" \
  || die "pg_restore failed and was rolled back; the api is stopped (deploy/compose.sh up -d api)."
"$compose" up -d api
echo "restore.sh: restored $dump"
