# DEVFORGE AI

<div align="center">

**Your local-first AI software engineering workbench.**

Plan, execute, review, approve, patch, and verify software engineering tasks with a controlled local runtime.

[![Local-first](https://img.shields.io/badge/Local--first-Yes-22c55e)](#)
[![OpenHands](https://img.shields.io/badge/OpenHands-1.60.1-2563eb)](infra/openhands/pyproject.toml)
[![Python](https://img.shields.io/badge/Python-3.12-3776ab)](backend/pyproject.toml)
[![React](https://img.shields.io/badge/React-19-61dafb)](frontend/package.json)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ed)](compose.yaml)
[![License](https://img.shields.io/badge/License-MIT-8b5cf6)](LICENSE)

**Current status:** [READY WITH DOCUMENTED LIMITATIONS](docs/PROJECT_STATUS.md) for a local agency demo.
Production readiness, private GitHub authorization, Browser Use, and commercial license clearance remain open.

</div>

## Contents

- [What DEVFORGE does](#what-devforge-does)
- [Verified workflow](#verified-workflow)
- [Interface gallery](#interface-gallery)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Docker Compose](#docker-compose)
- [Configuration](#configuration)
- [API overview](#api-overview)
- [Testing](#testing)
- [Security and privacy](#security-and-privacy)
- [GitHub integration](#github-integration)
- [Known limitations](#known-limitations)
- [Roadmap](#roadmap)
- [Documentation](#documentation)
- [Contributing](#contributing)
- [License](#license)

## What DEVFORGE does

DEVFORGE combines a focused React review surface with a FastAPI control plane and a dedicated OpenHands worker.

| Capability | What is implemented |
|---|---|
| Local task execution | Queue work for the dedicated worker and observe persisted lifecycle events |
| Managed workspaces | Create application-owned workspace directories without accepting arbitrary host paths |
| Real agent execution | Run OpenHands against the pinned Agent Server and local Ollama model |
| Artifact review | Register, digest-check, preview, and retrieve small UTF-8 text artifacts |
| Patch workflow | Persist immutable patch revisions, record human approval, and queue trusted-worker application |
| Verification | Run allowlisted verification commands through the worker and record real exit codes and output |
| GitHub public repositories | Discover branches and clone public repositories into managed workspaces |
| Local authentication | Protect the API with an environment-configured operator password and server-side sessions |
| Persistence | Preserve tasks, events, approvals, patches, verification records, and artifacts across restarts |

## Verified workflow

```mermaid
flowchart LR
    A[Authenticated operator] --> B[React frontend]
    B --> C[FastAPI control plane]
    C --> D[SQLite state and audit]
    C --> E[Dedicated worker heartbeat]
    E --> F[OpenHands Agent Server]
    F --> G[Ollama qwen2.5-coder:7b]
    F --> H[Managed disposable workspace]
    H --> I[Independent artifact verification]
    I --> C
    C --> J[Human approval]
    J --> K[Trusted worker patch application]
    K --> L[Trusted before/after verification]
```

The live acceptance path is evidenced in [TEST_EVIDENCE.md](docs/TEST_EVIDENCE.md), including a real file-editor task, SHA-256-matched artifact, restart retrieval, approved patch application, and before-fail/after-pass verification.

## Interface gallery

The following screenshots were captured from the running Playwright application.

<p>
  <img src="assets/screenshots/overview-desktop.png" alt="DEVFORGE desktop dashboard" width="49%">
  <img src="assets/screenshots/dashboard-tablet.png" alt="DEVFORGE tablet dashboard" width="49%">
</p>

<p>
  <img src="assets/screenshots/dashboard-mobile.png" alt="DEVFORGE mobile dashboard" width="49%">
  <img src="assets/screenshots/dashboard-small-mobile.png" alt="DEVFORGE small mobile dashboard" width="49%">
</p>


## Architecture

```mermaid
flowchart TB
    subgraph Local host
        UI[React / Vite]
        API[FastAPI]
        DB[(SQLite)]
        DATA[Managed workspaces and artifacts]
    end

    subgraph Compose runtime
        UI --> API
        API --> DB
        API --> DATA
        API --> WORKER[OpenHands worker]
        WORKER --> SERVER[Agent Server]
        SERVER --> SANDBOX[Disposable workspace]
    end

    WORKER --> OPROXY[Allowlist Ollama proxy]
    OPROXY --> OLLAMA[Windows Ollama]
```

Detailed component and trust-boundary documentation:

- [System overview](docs/architecture/system-overview.md)
- [Backend](docs/architecture/backend.md)
- [Frontend](docs/architecture/frontend.md)
- [Security](docs/architecture/security.md)
- [Deployment](docs/architecture/deployment.md)
- [Architecture decisions](docs/architecture/decisions/)

## Quick start

### Requirements

- Windows 11 + WSL 2 with Ubuntu
- Docker Desktop with WSL integration
- Python 3.12
- `uv`
- Node.js 24+
- npm
- Ollama with `qwen2.5-coder:7b` already available

### Local development

```bash
export DEVFORGE_AUTH_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"

cd backend
uv sync --frozen --extra dev

cd ../frontend
npm ci

cd ..
bash scripts/dev.sh
```

The launcher reports its loopback API and Vite URLs. It starts the API and frontend independently of worker availability.

For occupied ports:

```bash
DEVFORGE_API_PORT=18300 DEVFORGE_WEB_PORT=15186 bash scripts/dev.sh
```

Stop the launcher with `Ctrl+C`.

## Docker Compose

```bash
export DEVFORGE_AUTH_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export DEVFORGE_WEB_PORT=15193

docker compose up --detach --build --wait
```

Frontend: `http://127.0.0.1:15193/`
API health: `http://127.0.0.1:15193/api/v1/health`

Compose defaults to loopback-only frontend access. The API stays on an internal network; the dedicated worker alone receives Docker daemon access.

```bash
docker compose ps
docker compose logs --tail=100 api openhands-worker
docker compose down
```

Do not use destructive volume cleanup against valuable local data.

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `DEVFORGE_AUTH_PASSWORD` | Required local operator password, minimum 32 characters | Required |
| `DEVFORGE_SESSION_TTL_SECONDS` | Server-side session lifetime | `28800` |
| `DEVFORGE_WEB_PORT` | Host loopback frontend port | `5173` |
| `DEVFORGE_API_PORT` | Development API port | `18300` |
| `DEVFORGE_TASK_SUBMISSION_LIMIT` | Submission rate limit | `10` |
| `DEVFORGE_TASK_SUBMISSION_WINDOW_SECONDS` | Submission rate window | `3600` |
| `OPENHANDS_TASK_TIMEOUT_SECONDS` | Worker task timeout | `300` |
| `GITHUB_TOKEN` / `GH_TOKEN` | Optional authorized backend GitHub credential | Not set |

Never print, commit, or place credentials in task prompts. Private GitHub support is not claimed until an authorized private repository is successfully tested.

## API overview

Primary endpoint groups:

- `POST /api/v1/auth/login`
- `GET /api/v1/auth/session`
- `POST /api/v1/auth/logout`
- `GET /api/v1/health`
- `/api/v1/workspaces`
- `/api/v1/tasks`
- `/api/v1/tasks/{task_id}/artifacts`
- `/api/v1/tasks/{task_id}/patches`
- `/api/v1/patches/{patch_id}/approval`
- `/api/v1/patches/{patch_id}/apply`
- `/api/v1/patches/{patch_id}/verifications/request`
- `/api/v1/patches/{patch_id}/verifications`
- `/api/v1/github/status`
- `/api/v1/github/repositories`

Authentication is required for application resources except public health and authentication/session endpoints. Unsafe requests require an allowed `Origin`.

## Testing

```bash
# Backend
cd backend
uv run pytest -o addopts=
uv run ruff check devforge_api tests
uv run python -m compileall -q devforge_api tests

# Frontend
cd frontend
npm test -- --run
npm run typecheck
npm run lint
npm run build

# Browser and accessibility
cd frontend
npm run test:e2e

# Dependency audits
npm audit --omit=dev --audit-level=high
npm audit --audit-level=critical

# Compose
docker compose config --quiet
docker compose ps
```

Actual pass counts and live evidence are retained in [TEST_EVIDENCE.md](docs/TEST_EVIDENCE.md).

## Security and privacy

- One loopback-only local operator in the MVP
- HttpOnly, SameSite=Strict session cookies
- Five failed logins trigger a process-local 15-minute lockout
- Allowed-Origin checks on unsafe API requests
- Managed workspace and no-follow path validation
- Docker socket isolated to the worker
- Internal Agent Server network and bounded resource limits
- Artifact SHA-256 and exact-size verification
- Allowlisted verification commands
- Trusted-worker provenance required for verification evidence
- No automatic remote push or repository mutation

The application is not designed for public internet exposure or multi-tenant use. Prompts and artifacts may contain sensitive content.

## GitHub integration

Verified:

- Public repository metadata
- Public branch discovery
- Managed-workspace public clone
- Missing credential and failed clone states
- Credential-safe private-clone askpass transport

Not verified:

- Private repository access
- Push or pull-request operations
- Private token-backed repository discovery

No private credential is accepted or claimed verified unless the current environment contains an authorized token and a live private repository test succeeds.

## Known limitations

- Private GitHub support is unverified.
- Browser Use is deferred.
- The UI is built for a single local operator, not remote multi-user identity.
- HTTP is loopback-only; production HTTPS is not implemented.
- Commercial license/image/model notice clearance is incomplete.
- Crash-boundary, backup, and recovery evidence continues to expand.
- Native assistive-technology testing is not a substitute for completed manual screen-reader review.
- Docker daemon restart behavior remains platform-dependent.

See [REMAINING_WORK.md](docs/REMAINING_WORK.md), [RISK_REGISTER.md](docs/RISK_REGISTER.md), and [RELEASE limitations](docs/PROJECT_STATUS.md).

## Roadmap

- Complete private GitHub authorization with a disposable authorized repository
- Add an authorized Browser Use runtime only after target/network policy review
- Expand verification cancellation, timeout, and cleanup
- Complete clean-install and license/notice inventory
- Add stronger remote identity and HTTPS only after deployment requirements are approved

## Documentation

- [Project status](docs/PROJECT_STATUS.md)
- [Implementation tracker](docs/IMPLEMENTATION_TRACKER.md)
- [Test evidence](docs/TEST_EVIDENCE.md)
- [Remaining work](docs/REMAINING_WORK.md)
- [Decision log](docs/DECISION_LOG.md)
- [Risk register](docs/RISK_REGISTER.md)
- [Environment setup](docs/ENVIRONMENT_SETUP.md)
- [Architecture](docs/architecture/README.md)

## Contributing

Preserve existing work, use focused changes, add a regression test for behavior changes, and run the relevant backend/frontend/browser gates before submitting.

Do not commit secrets, generated database files, cookies, private clone directories, or test credentials.

## License

DEVFORGE AI source code is licensed under the [MIT License](LICENSE).

OpenHands, Docker images, Ollama, and the local model retain their own third-party license and notice obligations. The repository does not claim complete legal clearance for redistribution.
