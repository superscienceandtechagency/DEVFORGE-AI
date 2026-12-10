# Remaining work audit

The current checkout is **PARTIAL**, not demo-ready. This audit distinguishes unfinished implementation from work blocked by local services. Historical live OpenHands results remain documented in [test evidence](./TEST_EVIDENCE.md); they are not a fresh run against the current worktree.

## P0 — Safety and core demo blockers

| Status | Work | Evidence / next action |
|---|---|---|
| BLOCKED | Restore Ollama connectivity and run a fresh app-to-OpenHands task | Current `http://127.0.0.1:11434/api/tags` probe was connection-refused. Start Ollama with the configured model, verify Docker/WSL access, then run a task and confirm genuine worker events and hash-verified artifacts. |
| PARTIAL | Implement isolated, approval-bound patch application | The API now fails closed with 503. Implement application inside the existing isolated worker boundary; bind approval to operator identity, immutable patch digest and base revision; compare the current workspace revision; preserve rollback and audit evidence. |
| PARTIAL | Record genuine verification results | Public clients can no longer submit PASS/FAIL claims (503). Add worker-authenticated recording only after an actual command execution, with exact command, exit code, output, timeout/cancellation state, and patch/base digest. |
| PARTIAL | Complete approval identity and runtime enforcement | Approval routes require the current local session but persist a fixed `local-user` actor; the worker does not yet enforce a patch approval. Use an authenticated operator identity and require the worker to re-check the exact approval immediately before application. |

## P1 — Product workflow and acceptance gaps

| Status | Work | Evidence / next action |
|---|---|---|
| PARTIAL | Complete workspace/repository/task lifecycle in the UI | Repository association and clone API exist, but repository selection is not yet a complete end-to-end task execution workflow. Test creation, restart persistence, and worker execution from the browser. |
| PARTIAL | Complete investigation lifecycle | Create/list persistence exists; add explicit state transitions, timeline/evidence events, task/agent association, cancellation, and detail UI. |
| PARTIAL | Verify GitHub clone with a successful live operation | An earlier 300-second clone timed out. Controlled timeout now returns 504 and avoids a false association; retry a small authorized repository after connectivity recovers and verify the resulting local HEAD/remote. |
| VERIFIED | Run clean-start browser acceptance against the current backend | Latest `npm run test:e2e` started its own API and Vite servers; all 3 viewport tests passed. This covers core navigation and responsive overflow, not every page or workflow. |
| PARTIAL | Complete responsive and workflow E2E coverage | Login, workspace creation, task worker-gating, GitHub navigation, and visible mobile navigation labels are covered at desktop/tablet/mobile. Add real API-driven checks for investigation, code-change review, verification-unavailable state, artifact inspection, and runtime failure. |
| PARTIAL | Complete patch diff review UX | Patch revision API stores diff text and SHA-256; review UI displays revisions and approval state. Add task/repository selection, base-revision status, file-level diff presentation, approval actor/timestamp, and an honest disabled-application state. |

## P2 — Release readiness and deferred scope

| Status | Work | Evidence / next action |
|---|---|---|
| PARTIAL | Finish Docker crash/restart and resource-boundary testing | Existing tests cover bounded execution and some recovery behavior. Complete the documented process-kill, container restart, artifact-promotion, and SQLite journal boundary matrix on the supported Windows + WSL 2 environment. |
| PARTIAL | Finish dependency, license, and clean-install audit | Earlier dependency checks are historical. Re-run current audits, inventory Python/OpenHands image contents and notices, and validate a reproducible clean setup without exposing secrets or pulling unreviewed components. |
| NOT_IMPLEMENTED | Browser Use authorized-target proof of concept | Browser Use remains disabled/deferred. Do not enable until an authorized target, isolated runtime, network policy, and prompt-injection tests are in place. |
| PARTIAL | Accessibility and visual acceptance | Latest Overview screenshots were visually inspected at desktop/tablet/mobile; mobile navigation is labeled and usable by horizontal scrolling. There is no recorded assistive-technology audit or full page-by-page visual review. |

## Current continuation evidence

- Backend: 68 tests passed; Ruff and compileall passed.
- Frontend: 11 unit tests passed; TypeScript typecheck, ESLint, and production build passed. One concurrent first run timed out starting its Vitest worker; the standalone rerun passed.
- Playwright: 3 clean-start viewport tests passed; desktop/tablet/mobile Overview screenshots were refreshed and reviewed.
- No new live OpenHands execution was performed because Ollama was unreachable.
- Working tree changes remain uncommitted; nothing was pushed.

See [implementation tracker](./IMPLEMENTATION_TRACKER.md), [project status](./PROJECT_STATUS.md), and [risk register](./RISK_REGISTER.md) for tracked owners and risks.
