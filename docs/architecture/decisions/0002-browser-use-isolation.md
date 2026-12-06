# ADR 0002: Evaluate Browser Use separately and isolate its runtime

- **Status:** Approved architecture direction; proof of concept not run.
- **Date:** 2026-11-01

## Context

Browser automation is optional and must not inherit coding-workspace access or credentials. Research observed a dependency conflict between Browser Use 0.13.14's `anyio==4.12.1` and the OpenHands SDK workspace constraint `anyio>=4.14.2`.

## Decision

Keep browser automation disabled until an authorized-target proof of concept validates compatibility and safety. If integrated, use a separately pinned process/container and separately scoped profile/credentials. Enforce destination policy outside the model and require approval for consequential actions.

## Consequences

There is an operational boundary to maintain and test. A local proof of concept avoids a hosted-service dependency and cost decision. Version updates require renewed dependency, policy, and isolation tests.
