#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
AUTH_PASSWORD="${DEVFORGE_AUTH_PASSWORD:-}"
if [ "${#AUTH_PASSWORD}" -lt 32 ]; then
  printf '%s\n' "Set DEVFORGE_AUTH_PASSWORD to a local secret of at least 32 characters." >&2
  exit 1
fi

cd "$ROOT_DIR/backend"
DEVFORGE_AUTH_PASSWORD="$AUTH_PASSWORD" \
  DEVFORGE_DATA_DIR="${DEVFORGE_DATA_DIR:-/tmp/devforge-e2e}" \
  DEVFORGE_CORS_ORIGINS="${DEVFORGE_CORS_ORIGINS:-http://127.0.0.1:15181}" \
  uv run --no-sync uvicorn devforge_api.main:app \
    --host 127.0.0.1 --port "${DEVFORGE_API_PORT:-18000}" &
api_pid=$!

cleanup() {
  trap - EXIT INT TERM
  kill "$api_pid" 2>/dev/null || true
  wait "$api_pid" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${DEVFORGE_API_PORT:-18000}/api/v1/health" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

cd "$ROOT_DIR/frontend"
VITE_API_PROXY_TARGET="http://127.0.0.1:${DEVFORGE_API_PORT:-18000}" \
  npm run dev -- --host 127.0.0.1 --port 15181 --strictPort
