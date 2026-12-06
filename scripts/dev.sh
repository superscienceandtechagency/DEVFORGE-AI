#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
API_PORT="${DEVFORGE_API_PORT:-8000}"
WEB_PORT="${DEVFORGE_WEB_PORT:-5173}"
AUTH_PASSWORD="${DEVFORGE_AUTH_PASSWORD:-}"
if [ "${#AUTH_PASSWORD}" -lt 32 ]; then
  printf '%s\n' "Set DEVFORGE_AUTH_PASSWORD to a local secret of at least 32 characters." >&2
  exit 1
fi
if [ "$API_PORT" = "$WEB_PORT" ]; then
  printf '%s\n' "DEVFORGE_API_PORT and DEVFORGE_WEB_PORT must be different." >&2
  exit 1
fi
export DEVFORGE_DATA_DIR="${DEVFORGE_DATA_DIR:-$ROOT_DIR/data}"
export DEVFORGE_CORS_ORIGINS="${DEVFORGE_CORS_ORIGINS:-http://127.0.0.1:$WEB_PORT,http://localhost:$WEB_PORT}"
export VITE_API_PROXY_TARGET="http://127.0.0.1:$API_PORT"
export LLM_MODEL="${LLM_MODEL:-ollama/qwen2.5-coder:7b}"
export LLM_BASE_URL="${LLM_BASE_URL:-http://host.docker.internal:11434}"
export LLM_API_KEY="${LLM_API_KEY:-local-ollama}"
export OPENHANDS_SUPPRESS_BANNER=1
export OPENHANDS_SERVER_IMAGE="${OPENHANDS_SERVER_IMAGE:-ghcr.io/openhands/agent-server@sha256:72fb930d1a1a5395263241dd5996827f544cadf91fda6fa1e03c465110ceb043}"
OPENHANDS_PYTHON="${DEVFORGE_OPENHANDS_PYTHON:-$HOME/.local/share/devforge-ai/openhands-venv/bin/python}"
if [ ! -x "$OPENHANDS_PYTHON" ]; then
  printf 'OpenHands SDK environment not found at %s; install infra/openhands/pyproject.toml first.\n' "$OPENHANDS_PYTHON" >&2
  exit 1
fi

for port in "$API_PORT" "$WEB_PORT"; do
  if ! python3 -c '
import socket
import sys

with socket.socket() as listener:
    listener.bind(("127.0.0.1", int(sys.argv[1])))
' "$port"; then
    printf 'DEVFORGE port %s is already in use; choose another port explicitly.\n' "$port" >&2
    exit 1
  fi
done

cd "$ROOT_DIR/backend"
DEVFORGE_AUTH_PASSWORD="$AUTH_PASSWORD" uv run --no-sync uvicorn devforge_api.main:app --host 127.0.0.1 --port "$API_PORT" &
api_pid=$!
cd "$ROOT_DIR"
DEVFORGE_WORKER_ID="${DEVFORGE_WORKER_ID:-devforge-dev-worker}" \
  PYTHONPATH="$ROOT_DIR/backend:$ROOT_DIR" \
  "$OPENHANDS_PYTHON" "$ROOT_DIR/infra/openhands/worker.py" --poll-seconds 1 &
worker_pid=$!
unset AUTH_PASSWORD DEVFORGE_AUTH_PASSWORD

shutdown_api() {
  trap - EXIT INT TERM
  if kill -0 "$worker_pid" 2>/dev/null; then
    kill "$worker_pid" 2>/dev/null || true
    wait "$worker_pid" 2>/dev/null || true
  fi
  if kill -0 "$api_pid" 2>/dev/null; then
    kill "$api_pid" 2>/dev/null || true
    wait "$api_pid" 2>/dev/null || true
  fi
}
trap shutdown_api EXIT INT TERM

api_ready=false
for _ in $(seq 1 30); do
  if ! kill -0 "$api_pid" 2>/dev/null; then
    wait "$api_pid" || true
    printf '%s\n' "DEVFORGE API process exited before becoming ready." >&2
    exit 1
  fi
  if ! kill -0 "$worker_pid" 2>/dev/null; then
    wait "$worker_pid" || true
    printf '%s\n' "DEVFORGE OpenHands worker exited before becoming ready." >&2
    exit 1
  fi
  if python3 -c '
import json
from urllib.request import urlopen

with urlopen(__import__("sys").argv[1], timeout=2) as response:
    raise SystemExit(0 if json.load(response)["agent"]["available"] else 1)
' "http://127.0.0.1:$API_PORT/api/v1/health"; then
    api_ready=true
    break
  fi
  sleep 1
done
if [ "$api_ready" != true ]; then
  printf '%s\n' "DEVFORGE API and OpenHands worker did not become ready within 30 seconds." >&2
  exit 1
fi

cd "$ROOT_DIR/frontend"
npm run dev -- --host 127.0.0.1 --port "$WEB_PORT" --strictPort
