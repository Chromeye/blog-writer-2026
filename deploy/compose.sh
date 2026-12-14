#!/usr/bin/env bash
# Run docker compose for the Blog Agent with the repo-root .env, from any directory.
# The --env-file lets compose fill ${POSTGRES_PASSWORD} in DATABASE_URL; without it,
# compose would look for .env next to the compose file (deploy/), not at the repo root.
#   deploy/compose.sh up -d --build                 # db, api, web
#   deploy/compose.sh --profile local up -d --build # + Caddy on http://localhost:8088
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ ! -f "$root/.env" ]]; then
  echo "compose.sh: $root/.env is missing (copy .env.example and fill it in)" >&2
  exit 1
fi
exec docker compose --env-file "$root/.env" -f "$root/deploy/docker-compose.yml" "$@"
