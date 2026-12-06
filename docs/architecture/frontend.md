# Frontend

**Status:** React/TypeScript/Vite API-connected task and artifact flows are implemented; broader live-browser and accessibility acceptance remains incomplete.

## Current implementation

The UI consumes the versioned FastAPI API and displays actual worker availability, workspaces, tasks, recorded events, errors, and artifact previews. Task submission is disabled when the dedicated worker is unavailable and enters the persistent queue when it is ready. The UI polls active task state and exposes cancellation for queued/active tasks. Approval decisions are recorded but do not execute actions.

## Recommendation

Use React, TypeScript, and Vite for a standalone responsive UI. This fits a typed API client and a focused developer workflow without coupling the product UI to OpenHands Agent Canvas. Reconsider only if the upstream spike shows that extending Agent Canvas is materially safer and less duplicative.

Use accessible, established components and a small design system; choose a component library after an interface prototype. Avoid introducing a second state-management framework until UI state requires it.

## Main areas

- Dashboard with real recent projects, task states, and setup warnings.
- Workspace selection and canonical path / scope confirmation.
- Task composer with objective, acceptance criteria, workspace, and limits.
- Active run timeline with queued, running, awaiting approval, verifying, completed, failed, and cancelled states.
- Change review with files, diffs, verification status, and limitations.
- Browser sessions, shown only when the feature is configured and enabled.
- History, provider settings, security/policy settings, and help.

## Interaction requirements

No fake production data or inert controls. Show errors with correlation IDs and safe detail. Treat "not run" as distinct from pass/fail. Require explicit human approval for consequential actions. Provide keyboard access, visible focus, semantic labels, responsive layouts, and accessible status announcements.

## API relationship

The UI communicates only with the DEVFORGE API. It does not call OpenHands or Browser Use directly, store provider secrets, or determine authorization. API schemas and event transport remain to be verified during the implementation spike.
