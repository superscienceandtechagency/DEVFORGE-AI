# System overview

**Status:** Approved target architecture; a local authenticated SQLite/API/UI/OpenHands worker path is implemented and minimally verified. The diagram includes planned components not yet implemented.

## Current implementation boundary

The React/Vite UI calls FastAPI, which authenticates the local operator and persists managed workspace metadata, queued task records/events, approvals, audit events, leases, promotion journals, and artifact metadata in SQLite. A dedicated worker runs the pinned OpenHands Agent Server in an isolated workspace; only the worker has Docker daemon access. A real authenticated task produced an actual `file_editor` event and an independently verified artifact returned by the API. Approval decisions are audit records only; diff generation and Browser Use remain deferred.

## Logical architecture

```mermaid
flowchart LR
    U[Developer / reviewer] --> UI[DEVFORGE web UI]
    UI --> API[DEVFORGE API]
    API --> POLICY[Workspace and action policy]
    API --> TASKS[Task lifecycle and approvals]
    POLICY --> OH[OpenHands adapter]
    OH --> OHAS[OpenHands Agent Server]
    OHAS --> BOX[Disposable least-privilege workspace]
    BOX --> REPO[Selected project only]
    POLICY -. disabled until PoC approval .-> BU[Browser Use adapter]
    BU --> BROWSER[Isolated browser session]
    API --> DB[(Local task metadata)]
    API --> ART[Local artifacts and diffs]
    API --> AUDIT[Redacted audit events]
    CONFIG[Environment / secret manager] --> API
```

## Coding task flow

1. Select an authorized project and show its canonical path, dirty state where detectable, and intended access.
2. Validate the workspace against configured roots; assign a correlation ID and create a queued task.
3. Apply task policy and any required approval before dispatching through the versioned OpenHands adapter.
4. Relay lifecycle events without inventing progress. Support cancellation and bounded timeouts.
5. Collect available changes and verification results; distinguish passed, failed, and not run.
6. Present artifacts for deliberate human review. Completion does not imply acceptance or merge.

## Browser task flow

The browser adapter is disabled by default. After a separate authorized-target proof of concept, create a disposable isolated session; enforce destination/network policy outside the model; pause for consequential actions; record redacted actions; and ensure stop/cancel closes the session.

## Boundaries and non-goals

The UI never accesses agent filesystems directly. Agent execution does not inherit unrestricted host credentials. Browser and coding agents receive separate profiles, credentials, and permissions. This design does not propose public multi-tenant SaaS, unrestricted production deployment, or a new general-purpose agent framework.
