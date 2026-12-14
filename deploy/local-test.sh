#!/usr/bin/env bash
# The full stack in Docker on a development machine, behind a small Caddy:
# for testing the deployment setup, not for day-to-day coding.
#
#   deploy/local-test.sh up       build and start db, api, web, caddy → http://localhost:8088
#   deploy/local-test.sh down     stop api, web and caddy; the database keeps running
#   deploy/local-test.sh status   what is running
#   deploy/local-test.sh logs     follow the api's log
#
# The containers use the same database as a native API (`uv run uvicorn` on :8000).
# Never run both at once: each marks the other's running articles as interrupted.
# So `up` refuses while something answers on :8000; stop the native API first.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose="${COMPOSE:-$root/deploy/compose.sh}"
native="${NATIVE_API_URL:-http://127.0.0.1:8000}"

usage() {
  echo "usage: deploy/local-test.sh up | down | status | logs" >&2
  exit 2
}

case "${1:-}" in
  up)
    if curl -s -o /dev/null --max-time 2 "$native/api/health"; then
      echo "local-test.sh: a native API answers on $native; stop it first (Ctrl-C in its terminal)." >&2
      exit 1
    fi
    "$compose" --profile local up -d --build
    echo "local-test.sh: up. Open http://localhost:8088 (the api may need ~20 s to turn healthy)."
    echo "local-test.sh: when done: deploy/local-test.sh down"
    ;;
  down)
    "$compose" --profile local stop api web caddy
    ;;
  status)
    "$compose" --profile local ps
    ;;
  logs)
    "$compose" logs -f api
    ;;
  *)
    usage
    ;;
esac
