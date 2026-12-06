# ADR 0001: Keep OpenHands as the primary coding foundation

- **Status:** Approved architecture direction; minimal SDK acceptance verified; product adapter pending.
- **Date:** 2026-11-01

## Context

The product requirements designate OpenHands as the primary coding-agent foundation and require supported integration points rather than an unnecessary fork. Current official documentation describes a Python Software Agent SDK and a REST/WebSocket Agent Server.

## Decision

Preserve OpenHands as the coding engine. First validate the upstream-supported workflow independently. Prefer a thin adapter to the documented Agent Server interface for the DEVFORGE control plane; do not reproduce the agent runtime or assume a specific API schema before the spike. The pinned v1.60.1 SDK/Agent Server has since passed disposable file-editor acceptance through LiteLLM's local `ollama/` provider.

## Consequences

DEVFORGE owns product-specific workspace authorization, approvals, task history, audit, and review UX. Runtime details and version compatibility must be pinned and revalidated on upgrades. The SDK smoke does not implement application task submission, cancellation, persisted event ingestion, or independent verification. Agent Server's arbitrary tool execution remains a high-impact boundary requiring least privilege and isolation.
