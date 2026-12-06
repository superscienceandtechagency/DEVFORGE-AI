# Requirements traceability

**Baseline:** six draft DOCX documents, extracted and read on 2026-11-01.
**Status:** Updated against the lifecycle/approval/artifact foundation. Product-wide acceptance remains incomplete; statuses distinguish partial controls from verified full requirements.

| Requirement | Source | Current component / control | Verification evidence required | Status |
|---|---|---|---|---|
| PRD vision, local-first agency workbench | 01_PRD | Local workspace/task UI, API, and staged roadmap | Demonstrated coding vertical slice and setup guide | IN PROGRESS |
| OpenHands is primary coding foundation | 01_PRD, 04_ARCHITECTURE, 05_ROADMAP | Guarded runtime boundary; pinned SDK/Agent Server spike now passes a minimal disposable task | Exact upstream version, real file-editor actions, independently verified output, cleanup | IN PROGRESS |
| Optional Browser Use; separate validation | 01_PRD, 04_ARCHITECTURE, 05_ROADMAP | Isolated optional adapter; disabled by default | Authorized demo task, target policy, cancellation, secret-safe logs | DEFERRED |
| Human control and consequential approval | 01_PRD, 03_UX_UI, 06_QA_SECURITY | Review-stage approval records, decisions, audit API/UI; decisions do not execute actions | Approval/deny tests; prove no side effect before approval once a real runtime exists | IN PROGRESS |
| Reproducible Windows + WSL 2/Linux setup | 01_PRD, 05_ROADMAP | Local dev instructions and startup script | Clean setup with recorded versions and commands | IN PROGRESS |
| REQ-001 authorized workspace roots | 02_SRS | Managed app-owned directories under configured data root | Reject path syntax and symlinked storage; race/authorized-host-root behavior | IN PROGRESS |
| REQ-002 show workspace/scope before execution | 02_SRS, 03_UX_UI | Workspace selection in task form and task details | UI/API tests and manual browser-to-API smoke | IMPLEMENTED — NOT VERIFIED |
| REQ-003 task correlation IDs | 02_SRS | UUID task IDs and task-event links | Correlated structured logs across lifecycle and execution | IN PROGRESS |
| REQ-004 documented OpenHands interface | 02_SRS | Injectable runtime status boundary; disposable SDK/Agent Server acceptance passes; application adapter pending | Version-pinned API integration test from DEVFORGE task flow | IN PROGRESS |
| REQ-005 lifecycle states | 02_SRS | Validated internal transition graph and terminal timeout state; new API submissions remain blocked | Legal/illegal transition tests pass; live runner transitions remain unimplemented | IN PROGRESS |
| REQ-006 inspectable diffs | 02_SRS | Internal artifact metadata registration; task-scoped safe text listing and digest-checked preview UI/API | Traversal, symlink, size, digest-change and frontend text-render tests pass; real diff generation absent | IN PROGRESS |
| REQ-007 agent termination != success | 02_SRS | Completion transition is rejected without independent verification; no agent execution | Unit test confirms completion refusal; no real-agent result exists | IN PROGRESS |
| REQ-008 verification command and exit code | 02_SRS | Planned verification record | Passed, failed, and not-run cases persisted accurately | NOT STARTED |
| REQ-009 browser disabled until configured | 02_SRS | Feature reported as deferred; no Browser Use execution path | Default-disabled behavior test and tool exposure audit | IN PROGRESS |
| REQ-010 browser target policy | 02_SRS, 06_QA_SECURITY | Navigation and network-egress enforcement | Allowed/disallowed, redirect, private-IP, and download tests | DEFERRED |
| REQ-011 approval for consequential actions | 02_SRS, 03_UX_UI | Review-stage approval/rejection records and UI; decisions do not execute | API/UI decision checks pass; enforcement against an actual action remains unverified | IN PROGRESS |
| REQ-012 cancellation | 02_SRS | Blocked records can be cancelled; active API cancellation is rejected absent confirmed runtime shutdown | Tests verify blocked record cancellation and active cancellation refusal; process termination/cleanup unimplemented | IN PROGRESS |
| REQ-013 secret redaction | 02_SRS | Request bodies are not application-logged; free-text cancellation reasons are not persisted; prompts/artifacts remain sensitive | Sentinel test confirms cancellation text is not emitted into events/audit; comprehensive redaction remains absent | IN PROGRESS |
| REQ-014 approval audit | 02_SRS | Append-only approval/task audit rows, actor/result/time API, plus task timeline | Decision and audit record tests pass; actor is fixed `local-user`, not authenticated identity | IN PROGRESS |
| REQ-015 secure secret loading | 02_SRS | Required 32+ character single-operator password is read from `DEVFORGE_AUTH_PASSWORD`; opaque session tokens are stored as SHA-256 digests | Startup rejects missing/short passwords; login/session/expiry/revocation checks pass; no secret is committed | IN PROGRESS |
| Accessible functional interface | 03_UX_UI | Responsive UI and status semantics | UI tests pass; keyboard/screen-reader review remains | IN PROGRESS |
| Explicit errors and recovery | 02_SRS, 03_UX_UI, 06_QA_SECURITY | API 404/409/422 handling, frontend offline/error states, task timeout state recording | Backend transition and frontend offline/error tests pass; no timeout scheduler or recovery orchestration | IN PROGRESS |
| Security and release gates | 06_QA_SECURITY | Workspace boundaries, threat controls, tests, inventory, release review | Path/symlink, SQLite recovery, and single-operator session/origin tests pass; multi-user authorization, workspace-file backup, container review, and full license review remain | IN PROGRESS |
| No fabricated readiness or legal clearance | All six | Explicit runtime status and evidence documentation | API/UI tests and manual browser smoke show `blocked`; this does not establish legal clearance | VERIFIED |

Requirements dependencies: environment and provider selection preceded the OpenHands task spike; its bounded compatibility result informed the worker adapter. An authenticated local API task now passes through the queue, worker, Agent Server, verification, journaled promotion, and artifact API. The six phases remain in progress because broad lifecycle/security/release evidence is incomplete. Approval records do not execute actions. Browser proof of concept depends on an authorized target and remains independent of the coding-agent adapter. Remote deployment depends on authentication, authorization, isolation, backups, and monitoring.
