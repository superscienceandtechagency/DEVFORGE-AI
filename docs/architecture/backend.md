# Backend

**Status:** FastAPI/SQLite foundations and a bounded local OpenHands execution path are implemented; broader lifecycle/security acceptance remains incomplete.

## Current implementation

`backend/devforge_api/` provides versioned health, authentication, workspace, task, approval, audit, and artifact-preview endpoints. All data APIs require a local operator session; health and session/login discovery are public. `OpenHandsRuntime` reports available only when the dedicated worker has a fresh healthy heartbeat. Authenticated task requests are rejected when the worker is unavailable; otherwise they enter the persistent queue. The worker runs the pinned Agent Server, captures real tool events, independently verifies staged output, and promotes it for review through a filesystem/SQLite journal. One real authenticated end-to-end task has passed and its artifact was retrieved through the API.

The store enforces a transition graph for internal task lifecycle updates. Completion is deliberately rejected until an independent verification record is implemented. Active cancellation requests are persisted and the worker pauses the OpenHands conversation before confirming cancellation. Worker task timeout and stale lease recovery exist; final-image cancellation/timeout/crash acceptance must be rerun after the latest artifact journal changes.

Approval requests can only be recorded for tasks already in `review`; approve/reject decisions create task events and audit rows but never execute an action. Artifact registration is an internal store operation for review-stage tasks. Artifact reads use managed workspace-relative paths, reject symlinks/traversal, permit only bounded UTF-8 text types, and verify size and SHA-256 before preview. There is no public artifact-upload/path-registration API.

## Recommendation

Use a modular Python API (FastAPI is the current recommendation) because the OpenHands SDK and Browser Use are Python-first. Keep it a single deployable service for the local MVP. Do not add microservices, Redis, or a job framework until measured concurrency and recovery needs justify them.

Keep the OpenHands integration behind a typed adapter to Agent Server's documented REST/WebSocket APIs. Browser Use, if approved after its proof of concept, runs behind a separate adapter and preferably a separate process/container.

## Modules

- API and request validation.
- Workspace registry and canonical-path authorization.
- Task lifecycle, cancellation, timeout, and correlation.
- Agent adapters and runtime configuration. The worker alone has Docker daemon access; the API and Agent Server do not.
- Approval policy and decision records.
- Bounded artifact metadata and text preview; diff generation is not implemented.
- Single local operator authentication, opaque hashed expiring sessions, HttpOnly/SameSite=Strict cookie, login lockout, and exact Origin checks. Multi-user authorization and comprehensive redaction are not implemented.
- Health and diagnostics.

## Task states

Persist explicit blocked, queued, starting, running, verifying, review, completed, failed, cancelled, and timed-out states. Legal transitions are defined. Agent exit alone must not produce a verified-success state; completion remains unreachable without an independent verification record.

## API boundary

Version public API routes and validate every input. Keep upstream credentials server-side. The local service binds to loopback only. Mutating API requests require an allowed Origin, and all non-public routes require a live session. Any remote/private deployment still requires multi-user authorization, durable rate limits, HTTPS/Secure cookie configuration, and deployment review before exposure.

## Errors and operations

Return useful validation, not-found, conflict, and safe artifact errors. HTTP request bodies are not logged by application code; prompts remain in SQLite by design, and general prompt/artifact secret redaction is not implemented. Runtime shutdown and container cleanup were exercised for prior cancellation, timeout, and crash experiments, but these lifecycle checks need final-image revalidation.
