# Project status

**As of:** 2026-12-06
**As of autonomous closure:** 2026-12-10
**Overall:** PARTIAL — production-grade live Phase 3 integration is complete for public GitHub and local execution; Phase 4 live execution, Phase 5 approval/patch application, and Phase 6 worker verification are live-verified. Remaining external actions are private GitHub credentials and optional Browser Use authorization. Final release/license clearance is also incomplete.

## Milestone status snapshot

| Task ID | Status | Evidence summary |
|---|---|---|
| BASE-001 | VERIFIED | Repository/document audit and initial project baseline recorded |
| BASE-002 | VERIFIED | Local-first architecture and provider direction approved |
| ENV-001 | VERIFIED | Ollama proxy, Windows Ollama model, Docker networking, 16384 context, and worker startup are live-verified |
| OH-001 | VERIFIED | Ollama `/api/show` reports 32768 metadata, direct `/api/generate` with 16384 succeeded, `/api/ps` showed a 16384 runner, and real pinned OpenHands tool tasks completed. |
| OH-002 | VERIFIED | Final isolated task `839d8c38-78a3-4147-9ba7-5d3fc5920c3a` completed real file-editor execution and API SHA-256 verification. Create-time CPU/memory/swap/PID limits, internal network, allowlist proxy, authentication, cancellation/timeout, cleanup, and stale fencing passed. |
| CORE-001 | PARTIAL | Migration head 14; 93 backend tests passed. Patch, verification, public GitHub clone, restart persistence, and granular health are live-tested. Private credential and broader crash-boundary acceptance remain external/P2 |
| UI-001 | VERIFIED | 15 Vitest and 20 Playwright tests pass across five viewports; real login and live patch/verification browser workflows passed |
| BU-001 | NOT_IMPLEMENTED | Browser Use remains disabled and no POC task has run |
| QA-001 | PARTIAL | 68 Python tests, 11 frontend unit tests, and 3 clean-start Playwright viewport tests passed; Ruff, compileall, typecheck, lint, and build passed. Broad security, license, workflow, and crash-boundary reviews remain |
| REL-001 | PARTIAL | Historical loopback stack and bounded OpenHands acceptance are documented; current Ollama connection is refused. Clean install, live runtime recovery, and license/release gates remain |

## Current continuation checkpoint

- Current Git checkout is `main` at baseline commit `6e721ca`; existing changes are uncommitted and preserved. No commit or push was made.
- Clone timeout now returns HTTP 504, cleans only the generated staging path, and does not create a repository association on failure.
- Patch application fails closed because the API must not execute generated patches on the host. Client-supplied verification records likewise return HTTP 503; only a future trusted worker may record real execution evidence. Duplicate patch content cannot silently change its approved base revision.
- Backend: 69 tests passed; Ruff and compileall passed. Frontend: 11 tests passed; typecheck, ESLint, and production build passed. Playwright: 3 clean-start viewport tests passed. Desktop/tablet/mobile Overview screenshots were visually inspected; live screenshots are under `artifacts/ui/` and mobile navigation labels are visible. npm production audit found 0 vulnerabilities. Compose configuration validated. See [test evidence](./TEST_EVIDENCE.md).
- Ollama at `127.0.0.1:11434` refused the current connectivity probe. No fresh OpenHands task was run.

## Recovery checkpoint

- The previous session's proposed architecture and project-control documents survived in `docs/`.
- The project owner approved the proposed architecture and selected local inference with no paid usage.
- The project owner supplied verification that Windows Ollama, WSL, and a Docker container can reach the Ollama API and that a local `qwen2.5-coder:7b` chat inference succeeds from WSL.
- The initial recovery inspection found no application source or source-clone operation in progress. This continuation added the first application slice under `backend/`, `frontend/`, and `scripts/`; no interrupted code changes needed replaying.
- Historical recovery notes incorrectly reported no Git repository; the current checkout is a valid Git repository on `main`. Preserve its pre-existing and newly created worktree changes.
- The reproducible smoke harness and application worker use LiteLLM's `ollama/` provider with `reasoning_effort="none"`, expose only `file_editor`, record actual action events, independently verify collected bytes, and clean up the pinned Agent Server container. The application now queues and executes real tasks when the dedicated worker heartbeat is fresh.

## Audit

- The initial recovery inventory is historical. The current application is under `backend/`, `frontend/`, and `infra/openhands/`. Compose includes a dedicated worker and a loopback-only frontend. A real authenticated API task has reached review and returned its independently verified artifact; this is not a production deployment. Patch revisions and review UI/API now exist, but patch application is disabled until an isolated worker path is implemented.
- **Runtime unavailability root cause (historical repair):** `OpenHandsRuntime.availability()` is intentionally gated by `Store.worker_is_available()`, which requires a recent `ready`/`busy` worker heartbeat; it does not use a hardcoded success flag. The first real worker attempt failed with `FileNotFoundError: 'docker'` because OpenHands v1.60.1 `DockerWorkspace` shells out to Docker CLI. The pinned Docker CLI was added, and a real authenticated task subsequently passed. Current availability is false for the separate Ollama outage described below.
- **Current live runtime blocker (2026-11-09):** Docker Desktop 29.9.2 is now reachable, and the API/frontend are healthy, but the worker is restarting (34 restarts observed) at `build_worker()` because `_verify_ollama_from_docker()` raises `RuntimeError: Docker-to-Ollama connectivity probe failed`. From WSL, both `http://127.0.0.1:11434/api/tags` and `http://host.docker.internal:11434/api/tags` refused connections. The API therefore reports `agent.available=false`; no new live task or final-image lifecycle test can run until Ollama is started and exposes the configured model to WSL/Docker.
- The current `git status` and recent log were verified: branch `main`, baseline commit `6e721ca`, with the continuation's changes uncommitted.
- All six DOCX files were successfully text-extracted and read. They explicitly describe requirements as a draft, not proof of implementation.
- Environment is Ubuntu 24.04 on WSL 2. Docker Desktop 29.9.2 is reachable through the Windows Docker CLI and WSL Docker socket. WSL and a Docker container can reach the Windows Ollama API; direct WSL inference with `qwen2.5-coder:7b` succeeded.
- The owner reports successful WSL chat inference with `qwen2.5-coder:7b`; model metadata reports 7.6B parameters, Q4_K_M quantization, a 32768-token context length, and completion/tools/insert capabilities. A separate pinned OpenHands disposable task now verifies actual file-editor tool execution. These model metadata and chat results alone remain insufficient evidence of general compatibility.
- No hosted provider or paid-service use was approved. No credentials were requested in chat. The successful task used the local Ollama provider route and the existing model.
- Upstream documentation and release metadata were inspected on 2026-11-01. This is research, not a source clone, compatibility test, or license clearance.

## Recovery assessment

- **Completed with recorded evidence:** current-tree and requirements inventory, approved architecture, bounded local Ollama/OpenHands compatibility, backend/frontend locks, SQLite maintenance, authenticated loopback Compose, real OpenHands tasks, live browser acceptance, and a real authenticated API-to-worker-to-Agent-Server task with independently verified bytes and artifact retrieval. A consistent full-app backup restored to an isolated volume; its API authenticated and returned a persisted review task and hash-verified artifact. This continuation's full Python suite passed (**64 passed, 1 skipped, 4 subtests passed**); the isolated rebuilt worker image passed all 18 worker tests. Ruff and compileall passed. A live pinned Agent Server rejected missing and wrong credentials, accepted the configured key, and showed the expected CPU/memory/swap/PID limits, loopback-only host binding, no mounts, and unprivileged mode. Eight frontend tests, ESLint, TypeScript/Vite build, and Python compilation passed. The current worker is not ready because Ollama is unavailable.
- **In progress:** task lifecycle, worker leases/fencing, single-operator authentication, event capture, independent verifier, hashed staging/promotion journal, API artifact preview, and readiness-aware UI are implemented. The pinned OpenHands 1.60.1 dependency and a live Agent Server both returned 401 for missing/wrong keys and 200 for the configured key. Resource caps are applied after Agent Server startup and health check, so a pre-limit startup interval remains. Current API/worker reachability is blocked by Ollama being unavailable as recorded above. Runtime egress isolation, durable task-submission rate limiting, deeper crash injection at every promotion boundary, and license/release review remain. The active Ollama context previously measured 4096 tokens against OpenHands' documented 16384 minimum; this guard remains unresolved.
- The reproducible OpenHands environment validator passed for pinned packages, WSL chat inference, Docker-to-Ollama access, and local Agent Server image availability. It reports model context metadata 32768 and active runner context 4096; OpenHands v1.60.1 requires at least 16384. Qwen2.5-Coder-7B is the current local model; its reported official license is Apache-2.0. Preserve its license and required notices if redistributing model artifacts.
- **Historical failures:** the `/v1` and `ollama_chat` routes produced content-encoded JSON or reasoning-setting errors, while the prompt-mocked route produced invalid tool calls. LiteLLM's documented `ollama/` provider route, combined with `reasoning_effort="none"`, subsequently produced real registered OpenHands file-editor actions. The active Ollama context remains 4096 (the server default) despite model metadata advertising 32768; the minimal tasks fit, but longer-context work is not verified.
- **Verified:** OH-001 now passes the pinned v1.60.1 disposable acceptance: OpenHands read `/workspace/README.md` through `file_editor.view`, created `/workspace/openhands_acceptance.txt` through `file_editor.create` with exact bytes, reached `FINISHED`, passed independent byte/size/encoding verification, and its temporary container was removed. A second real task created `/workspace/add.py` and passed `add(2, 3) == 5`. Detailed commands and identifiers are in [test evidence](./TEST_EVIDENCE.md).
- **Verified application integration:** after the final API/worker/frontend image rebuild, `GET /api/v1/health` reported the OpenHands worker available for `qwen2.5-coder:7b`. Authenticated submission created task `050466e8-c60c-4167-9774-42bc7366d38b`; it reached `review`, emitted an actual `agent_tool_call` for `file_editor.create`, passed safe staging/hash verification and atomic no-replace promotion, and the authenticated artifact preview returned the exact requested bytes (50 bytes; SHA-256 `34e0168fcc8eaf1bd4108cefde1abb30f0a909c6b6f9c2ae12054295bd8b8af6`). Agent Server container cleanup was checked. This single-task acceptance does not prove broad reliability.
- **In progress:** artifact promotion uses per-task private staging, SHA-256 manifest, durable SQLite journal, no-follow path traversal, Linux `renameat2(RENAME_NOREPLACE)`, and idempotent recovery. Tests inject interruption after one of two files is moved, confirm roll-forward, and ensure conflicting existing workspace content and stale worker leases are rejected. Multi-stage process-kill testing and recovery under real container failure remain open.
- **Current blocker:** Ollama at `127.0.0.1:11434` refused the API probe; fresh agent execution remains blocked. Git commands work in the current repository.
- **No implementation was lost:** the interrupted operation was the approval request; no in-progress code or external operation was running.

## Requirements summary

The baseline calls for a local-first AI coding workbench with OpenHands primary, optional independently validated Browser Use, authorized workspaces, task lifecycle/cancellation, approvals, reviewable diffs, truthful verification, safe secrets/logs, reproducible WSL setup, and staged deployment. Client-facing multi-tenancy and unrestricted production deployment are explicitly out of MVP.

SRS requirements REQ-001–REQ-015 cover workspace roots/scope, correlation IDs, supported OpenHands integration, task states, diffs, truthful verification, disabled-by-default browser use, browser target policy, consequential-action approval, cancellation, redaction, approval audit, and external secret loading.

## Approved architecture direction

See [architecture](./architecture/README.md). The approved MVP direction is a typed React/TypeScript UI, modular Python API, thin OpenHands Agent Server adapter, isolated optional Browser Use runtime, local SQLite metadata, and loopback-only development. The core task execution path is implemented and minimally verified; approvals do not execute actions, diffs are absent, and release/deployment acceptance remains incomplete.

## Next tasks

1. Complete crash-boundary tests for staging, promotion, journal state updates, restore, cleanup, and SQLite commit boundaries.
2. Verify API/worker/agent restart behavior after Docker Desktop connectivity is restored.
3. Complete live backup/restore interruption and authorization/approval enforcement acceptance.
4. Finish license/image notice review and release readiness evidence.

The earlier blocked-state UI smoke and the latest live task acceptance are distinct evidence; see [test evidence](./TEST_EVIDENCE.md) and [implementation tracker](./IMPLEMENTATION_TRACKER.md).

## README and frontend transformation baseline (2026-12-10)

- Initial frontend baseline: 15 Vitest tests and production build passed.
- Initial route audit covered Overview, Workspaces, Projects, New task, Task history, Investigations, AI Agents, Artifacts, Approvals, Code Changes, Verification, GitHub, and Settings.
- Initial visual direction used a compact dark workbench; primary weaknesses were thin README presentation, repeated flat panels, limited health hierarchy, and tablet/mobile table containment.
- The README now uses verified capabilities, architecture diagrams, setup, Compose, API, testing, security, limitations, roadmap, and real Playwright screenshots.
- The frontend uses centralized semantic tokens, clearer surface elevation, restrained motion, 40px controls, and strict table containment.
- Browser Use remains deferred and no mock UI was added.

## Final release audit (2026-12-10)

- Public GitHub branch discovery and clone are verified through the containerized API.
- No `GITHUB_TOKEN` or `GH_TOKEN` is configured in the current environment. Private repository access is not verified.
- Missing credentials are returned truthfully as disconnected GitHub state. Unauthorized/nonexistent clone requests return HTTP 502 without a credential or remote repository write.
- Private-clone implementation uses Git askpass environment/temporary script and keeps the token out of Git URLs and subprocess arguments.
- Browser Use remains explicitly deferred; there is no browser automation task or working integration.
- No hardcoded credential patterns or private key files were found in tracked source.
- SQLite integrity and foreign keys passed.
- Docker Compose API, frontend, Ollama proxy, and worker are healthy at host port `15193`.
- Final security/dependency verdict is local-agency-demo ready with documented private GitHub, Browser Use, production identity, HTTPS, and release-license limitations.
