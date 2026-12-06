# Data and persistence

**Status:** SQLite schema version 3 implemented for workspaces, task records/events, approvals, audit events, artifact metadata, and hashed local operator sessions. Offline maintenance commands provide database integrity checks, online backup, validated copy restore, and dry-run-first backup pruning. Workspace-file backup, automated retention, and complete recovery remain incomplete.

## Current schema

`backend/devforge_api/store.py` applies ordered SQLite migrations tracked by `PRAGMA user_version`. Schema version 1 creates the original workspace/task/event tables; version 2 adds structured event metadata, approvals, audit events, and artifact metadata; version 3 adds hashed, expiring operator sessions. Migrations run transactionally and reject databases created by a newer app version.

Workspace IDs are generated UUIDs and directories are managed under the configured app data directory. Tasks currently enter only `blocked`; lifecycle transition helpers enforce legal transitions and terminal states. Completion is refused because no independent verification record is available. Approval decisions are persisted with a fixed `local-user` actor; they are records only and do not trigger work. Artifact metadata stores a workspace-relative path, text media type, byte size, and SHA-256 digest; no host absolute path is returned by the API.

Verification records, provider configuration, prompt minimization, and deletion policies remain unimplemented.

## Database maintenance

Run maintenance commands from `backend/` with the locked environment. The
backup command uses SQLite's online backup API, validates SQLite integrity
and foreign keys, writes with owner-only permissions, and refuses to overwrite
an existing backup. It is safe to run while the API is using the database:

```bash
uv run python -m devforge_api.maintenance backup ../data/devforge.sqlite3 ../data/backups
uv run python -m devforge_api.maintenance check ../data/backups/devforge-backup-<timestamp>.sqlite3
```

Restore always writes a validated backup to a **new, non-existing** destination.
It never overwrites the live database. Stop DEVFORGE before any operator-managed
replacement of the live database; validate the recovered file first:

```bash
uv run python -m devforge_api.maintenance restore ../data/backups/devforge-backup-<timestamp>.sqlite3 ../data/recovered.sqlite3
uv run python -m devforge_api.maintenance check ../data/recovered.sqlite3
```

Retention pruning is manual and previews candidates by default. It targets only
regular, non-symlink files with the DEVFORGE backup naming pattern; deletion
requires the explicit `--apply` flag:

```bash
uv run python -m devforge_api.maintenance prune ../data/backups --older-than-days 30
uv run python -m devforge_api.maintenance prune ../data/backups --older-than-days 30 --apply
```

These commands cover SQLite metadata only. They do not back up workspace
directories or artifact contents, encrypt backups, or store them off-host.
Backup files contain prompts and other potentially sensitive local data; keep
them private and do not treat this procedure as a complete disaster-recovery
plan.

## MVP recommendation

For a single-user, local-only MVP, use SQLite for task metadata and approval/audit records, plus a controlled application-data directory for artifacts. This avoids an operational database service before multi-user requirements exist. SQLite is not a substitute for authorization or workspace isolation.

Migrate to PostgreSQL only when a private team deployment needs concurrent users, stronger operational controls, or centralized backups. Client-facing multi-tenancy is explicitly future scope and requires a separate isolation review.

## Logical records

- **Workspace:** stable ID, canonical authorized root, display label, creation/update metadata.
- **Task:** ID, correlation ID, requester, workspace ID, bounded request, state, timestamps, outcome.
- **Approval:** task ID, constrained action type, decision, fixed local actor, timestamps.
- **Verification:** task ID, command identifier, working directory, exit code, run time, artifact reference.
- **Audit event:** task ID, actor, action, result, timestamp, redacted structured metadata.
- **Artifact:** task/workspace IDs, relative path, constrained text media type, size, digest, creation time.
- **Provider configuration:** non-secret provider/model metadata; secret values remain in environment/secret manager.

Do not persist raw API keys, cookies, or tokens in audit rows. Submitted prompts are retained in task rows; users are warned not to submit secrets. Artifact preview is limited to 1 MB of UTF-8 text and rechecks the digest on every read. Database backup, integrity checking, copy restore, and operator-triggered retention pruning are implemented; workspace files, automated retention, deletion, encrypted/off-host backup, and user authorization remain required before private deployment.
