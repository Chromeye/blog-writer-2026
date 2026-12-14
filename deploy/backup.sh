#!/usr/bin/env bash
# Weekly backup of the Blog Agent: the database and the config that is not in git.
#
#   deploy/backup.sh            (BACKUP_DIR from the environment, else from .env)
#
# Writes into BACKUP_DIR, an absolute path that must already exist. On a separate
# drive, use a folder created ON the drive (e.g. <mount point>/blog-agent), not the
# mount point itself: if the drive is not mounted, the folder is missing and the
# backup stops, instead of writing to the empty mount point on the system disk.
# It writes:
#   YYYY-MM-DD-db.dump          pg_dump -Fc of the whole database (articles, chats,
#                               spend and the LangGraph checkpoints)
#   YYYY-MM-DD-config.tar.gz    .env, deploy/models.json, blog_samples/
# and keeps the newest 8 of each kind. Files are readable by their owner only: the
# config archive holds .env with API keys. Nothing is deleted unless both new files
# were written. Restore a dump with deploy/restore.sh.
#
# Cron, weekly (Sunday 03:00):
#   0 3 * * 0 <install dir>/deploy/backup.sh >> <backup dir>/backup.log 2>&1
set -euo pipefail
umask 077

KEEP=8
root="${BLOG_AGENT_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
compose="${COMPOSE:-$root/deploy/compose.sh}"

die() {
  echo "backup.sh: $*" >&2
  exit 1
}

if [[ -z "${BACKUP_DIR:-}" && -f "$root/.env" ]]; then
  BACKUP_DIR="$(sed -n 's/^BACKUP_DIR=//p' "$root/.env" | tail -n 1)"
  BACKUP_DIR="${BACKUP_DIR%\"}"
  BACKUP_DIR="${BACKUP_DIR#\"}"
fi
[[ -n "${BACKUP_DIR:-}" ]] || die "BACKUP_DIR is not set (set it in .env or the environment)"
[[ -d "$BACKUP_DIR" ]] || die "backup folder $BACKUP_DIR does not exist (is the drive mounted?)"
# Some drives (vfat, exFAT, network shares) or a folder owned by another user refuse
# chmod: warn, the files are still written with umask 077.
chmod 700 "$BACKUP_DIR" 2>/dev/null \
  || echo "backup.sh: warning: could not chmod 700 $BACKUP_DIR" >&2

day="$(date +%F)"
db="$BACKUP_DIR/$day-db.dump"
cfg="$BACKUP_DIR/$day-config.tar.gz"
trap 'rm -f "$db.partial" "$cfg.partial"' EXIT

"$compose" exec -T db pg_dump -U blog -Fc blog > "$db.partial" \
  || die "pg_dump failed (is the db container running?)"
[[ -s "$db.partial" ]] || die "pg_dump wrote nothing"

config=(.env deploy/models.json)
[[ -d "$root/blog_samples" ]] && config+=(blog_samples)
# COPYFILE_DISABLE: macOS tar would otherwise add ._* metadata files (read as tone samples on Linux).
COPYFILE_DISABLE=1 tar -czf "$cfg.partial" -C "$root" "${config[@]}" || die "could not archive the config"

mv "$db.partial" "$db"
mv "$cfg.partial" "$cfg"

# Dates sort by name: keep the newest $KEEP of each kind.
for kind in db.dump config.tar.gz; do
  find "$BACKUP_DIR" -maxdepth 1 -name "????-??-??-$kind" -print | sort -r \
    | tail -n +$((KEEP + 1)) | while IFS= read -r old; do rm -f -- "$old"; done
done

echo "backup.sh: wrote $(basename "$db") and $(basename "$cfg") to $BACKUP_DIR"
