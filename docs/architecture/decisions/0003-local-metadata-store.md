# ADR 0003: Use local metadata persistence for the single-user MVP

- **Status:** Approved; initial schema and versioned migrations implemented.
- **Date:** 2026-11-01

## Context

The product baseline targets local agency developers first; client-facing multi-tenancy is not an MVP feature. Persistent task states, approvals, verification evidence, and audit events are required.

## Decision

Start with SQLite for local metadata and an application-owned directory for artifacts. Do not add a remote database, cache, or job broker without demonstrated need. Consider PostgreSQL for a private team deployment after authentication, authorization, backup, and isolation requirements are defined.

## Consequences

The implementation is operationally simple but single-host. Migrations now use transactional `PRAGMA user_version`; file permissions have initial checks. Retention, backup/restore, authenticated audit identity, and safe deletion still need implementation and tests.
