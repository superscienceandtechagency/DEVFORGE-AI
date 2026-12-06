# DEVFORGE AI

DEVFORGE is a local-first coding workbench. An authenticated task can be queued
through FastAPI, executed by the dedicated OpenHands worker and pinned Agent
Server, independently verified, safely promoted, and retrieved through the
artifact API. One real end-to-end acceptance has passed; broad lifecycle,
security, recovery, and release gates remain in progress. Browser Use remains
deferred.

The backend enforces an internal task-state transition graph and will not mark
a task completed without independent verification. Approval/rejection records
and audit history are available only for tasks that reach review; decisions
are records and do not execute actions. Registered artifact metadata can be
listed and small UTF-8 text files previewed through a path/symlink-checked,
digest-checked endpoint. Artifact promotion uses a durable journal and refuses
conflicting workspace writes.

## Agency showcase UI

The React application provides a loopback-only product shell with Overview,
Workspaces, New task, Task history, Artifacts, Approvals, GitHub, and Settings
routes. The UI uses live FastAPI health/workspace/task/artifact/session data;
it does not substitute demo metrics or fake task progress. Desktop, tablet,
and mobile Playwright workflows verify login, workspace creation, runtime
gating, GitHub navigation, and horizontal overflow.

The GitHub view is read-only. It uses the local `gh` CLI for account status,
repository discovery, and branch discovery. DEVFORGE never returns or stores
the GitHub token in browser state. Remote push, commit, pull-request creation,
repository clone, and task execution against a GitHub repository are not
currently implemented.

## Local development

Requirements: WSL 2/Linux, Python 3.12+, `uv`, Node.js 24+, npm, Docker Desktop
with WSL integration, and the local Ollama model `qwen2.5-coder:7b`.

Set a local operator password before starting the API. Generate a random secret
and keep it in a password manager; do not commit it or paste it into source
files:

```bash
export DEVFORGE_AUTH_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
printf 'DEVFORGE local login password: %s\n' "$DEVFORGE_AUTH_PASSWORD"
```

```bash
cd backend
uv sync --frozen --extra dev
cd ../frontend
npm ci
cd ..
bash scripts/dev.sh
```

Open the Vite URL printed in the terminal (normally
`http://127.0.0.1:5173`). The API and frontend bind to loopback. `Ctrl+C` stops
the frontend and the script stops its API process. Data is stored under
`./data` by default; set `DEVFORGE_DATA_DIR` to change it. Do not expose these
development services to an untrusted network.

If either default port is occupied, set `DEVFORGE_API_PORT` and/or
`DEVFORGE_WEB_PORT` to distinct available loopback ports before starting.

For production frontend assets and checks:

```bash
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

```bash
cd backend
uv run ruff check devforge_api tests
uv run pytest
```

### Backup and recovery

For the full local application state, stop the stack first. The backup command
refuses active tasks and creates a private, hash-manifested directory containing
the SQLite database, workspace files, and artifact-promotion staging. It
validates SQLite integrity, foreign keys, and every registered artifact's size
and SHA-256. Keep backups outside the repository and protect them as sensitive
data: task prompts and results may contain private information.

```bash
mkdir -p "$HOME/devforge-backups"
docker compose stop frontend openhands-worker api
docker compose run --rm --no-deps \
  -v "$HOME/devforge-backups:/backups" api \
  python -m devforge_api.maintenance backup-app /data /backups
docker compose up -d
```

Restore into a new directory within the persistent data volume. This never
replaces the existing data. Stop all services, run the restore, then point both
the API and worker at the restored directory before starting the stack:

```bash
docker compose stop frontend openhands-worker api
docker compose run --rm --no-deps \
  -v "$HOME/devforge-backups:/backups:ro" api \
  python -m devforge_api.maintenance restore-app \
  /backups/devforge-app-backup-<timestamp> /data/restored
export DEVFORGE_CONTAINER_DATA_DIR=/data/restored
docker compose up -d
```

The restore validates the manifest and artifact hashes, then atomically
publishes a new data directory without replacing an existing path. Verify API
health and task/artifact retrieval before using it. To return to the original
data, stop the stack, unset `DEVFORGE_CONTAINER_DATA_DIR`, and start it again. Keep the
stack stopped during backup and restore; the commands do not encrypt backups or
provide off-host storage.

SQLite-only backup and restore remain available for database maintenance:

```bash
uv run python -m devforge_api.maintenance backup ../data/devforge.sqlite3 ../data/backups
uv run python -m devforge_api.maintenance check ../data/backups/devforge-backup-<timestamp>.sqlite3
uv run python -m devforge_api.maintenance restore ../data/backups/devforge-backup-<timestamp>.sqlite3 ../data/recovered.sqlite3
uv run python -m devforge_api.maintenance prune ../data/backups --older-than-days 30
```

Retention pruning is dry-run by default; add `--apply` only after reviewing
the listed candidates.

The API requires the `DEVFORGE_AUTH_PASSWORD` environment variable (minimum
32 characters). It creates a single local operator session using an HttpOnly,
SameSite=Strict cookie; sessions expire after 8 hours by default. Set
`DEVFORGE_SESSION_TTL_SECONDS` to adjust the lifetime (5 minutes to 7 days).
Five failed login attempts trigger a 15-minute process-local lockout. Unsafe
API requests require an allowed `Origin`. The current HTTP cookie defaults are
for loopback-only development; do not expose the app remotely or disable TLS
cookie protection for a non-loopback deployment.

The local Compose stack in `compose.yaml` starts the API, dedicated worker,
and frontend. It binds the frontend to loopback, uses digest-pinned base
images, and persists data in a named volume. The API remains on an internal
network; only the worker receives the Docker socket to start isolated Agent
Server containers. Set `DEVFORGE_AUTH_PASSWORD` before startup:

```bash
export DEVFORGE_AUTH_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose --env-file .env.example up -d --build
```

The worker requires Docker Desktop/WSL Docker socket access, the pinned Agent
Server image already available locally, and Ollama reachable at
`host.docker.internal:11434`. Compose does not pull the agent image at runtime.
This local setup is not production-ready; the frontend ingress network permits
outbound connectivity, and backups, broader recovery/security gates, and
complete image/dependency notices remain outstanding.

See [environment setup](docs/ENVIRONMENT_SETUP.md),
[project status](docs/PROJECT_STATUS.md), and
[test evidence](docs/TEST_EVIDENCE.md) for limitations and verified results.
