from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from uuid import UUID, uuid4

from devforge_api.models import (
    Approval,
    ApprovalAction,
    ApprovalStatus,
    Artifact,
    ArtifactPreview,
    AuditEvent,
    Investigation,
    PatchRevision,
    RepositoryAssociation,
    Task,
    TaskEvent,
    TaskStatus,
    VerificationResult,
    Workspace,
)

ARTIFACT_MAX_BYTES = 1_000_000
WORKSPACE_FILE_MAX_BYTES = 1_000_000
WORKSPACE_TOTAL_MAX_BYTES = 10_000_000
WORKSPACE_MAX_FILES = 500
ARTIFACT_MEDIA_TYPES = frozenset(
    {"text/plain", "text/markdown", "text/x-diff", "application/json"}
)

TASK_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.BLOCKED: frozenset({TaskStatus.CANCELLED}),
    TaskStatus.QUEUED: frozenset(
        {TaskStatus.STARTING, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.TIMED_OUT}
    ),
    TaskStatus.STARTING: frozenset(
        {TaskStatus.RUNNING, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.TIMED_OUT}
    ),
    TaskStatus.RUNNING: frozenset(
        {TaskStatus.VERIFYING, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.TIMED_OUT}
    ),
    TaskStatus.VERIFYING: frozenset(
        {TaskStatus.REVIEW, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.TIMED_OUT}
    ),
    TaskStatus.REVIEW: frozenset(
        {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.COMPLETED: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
    TaskStatus.TIMED_OUT: frozenset(),
}

MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        """CREATE TABLE IF NOT EXISTS workspaces (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
            prompt TEXT NOT NULL, status TEXT NOT NULL, outcome TEXT, error TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS task_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES tasks(id),
            kind TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL
        )""",
        (
            "CREATE INDEX IF NOT EXISTS tasks_workspace_created "
            "ON tasks(workspace_id, created_at DESC)"
        ),
        "CREATE INDEX IF NOT EXISTS task_events_task_created ON task_events(task_id, created_at)",
    ),
    (
        "ALTER TABLE task_events ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'",
        """CREATE TABLE IF NOT EXISTS approvals (
            id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES tasks(id),
            action TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
            decided_at TEXT, decided_by TEXT
        )""",
        "CREATE INDEX IF NOT EXISTS approvals_status_created ON approvals(status, created_at)",
        """CREATE TABLE IF NOT EXISTS audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT REFERENCES tasks(id),
            operation TEXT NOT NULL, actor TEXT NOT NULL, result TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS audit_events_task_created ON audit_events(task_id, created_at)",
        """CREATE TABLE IF NOT EXISTS artifacts (
            id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
            workspace_id TEXT NOT NULL REFERENCES workspaces(id), relative_path TEXT NOT NULL,
            media_type TEXT NOT NULL, size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
            sha256 TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(task_id, relative_path)
        )""",
    ),
    (
        """CREATE TABLE IF NOT EXISTS auth_sessions (
            token_hash TEXT PRIMARY KEY CHECK(length(token_hash) = 64),
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS auth_sessions_expiry ON auth_sessions(expires_at)",
        """CREATE TABLE IF NOT EXISTS task_leases (
            task_id TEXT PRIMARY KEY REFERENCES tasks(id),
            worker_id TEXT NOT NULL,
            acquired_at TEXT NOT NULL,
            heartbeat_at TEXT NOT NULL,
            lease_expires_at TEXT NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS task_leases_expiry ON task_leases(lease_expires_at)",
    ),
    (
        "ALTER TABLE tasks ADD COLUMN cancel_requested_at TEXT",
        "ALTER TABLE tasks ADD COLUMN cancel_reason TEXT",
        """CREATE TABLE IF NOT EXISTS worker_heartbeats (
            worker_id TEXT PRIMARY KEY,
            heartbeat_at TEXT NOT NULL,
            status TEXT NOT NULL,
            detail TEXT
        )""",
        "CREATE INDEX IF NOT EXISTS worker_heartbeats_at ON worker_heartbeats(heartbeat_at)",
    ),
    (
        """CREATE TABLE IF NOT EXISTS artifact_promotion_journal (
            task_id TEXT PRIMARY KEY REFERENCES tasks(id),
            workspace_id TEXT NOT NULL REFERENCES workspaces(id),
            worker_id TEXT NOT NULL,
            manifest_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
    ),
    (
        """CREATE TABLE IF NOT EXISTS rate_limit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scope TEXT NOT NULL,
            identity_key TEXT NOT NULL,
            occurred_at TEXT NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS rate_limit_events_lookup "
        "ON rate_limit_events(scope, identity_key, occurred_at)",
    ),
    (
        "ALTER TABLE tasks ADD COLUMN idempotency_key TEXT",
        "CREATE UNIQUE INDEX IF NOT EXISTS tasks_idempotency_key_unique "
        "ON tasks(idempotency_key) WHERE idempotency_key IS NOT NULL",
    ),
    (
        """CREATE TABLE IF NOT EXISTS worker_fencing_tokens (
            worker_id TEXT PRIMARY KEY,
            fencing_token INTEGER NOT NULL CHECK(fencing_token > 0),
            issued_at TEXT NOT NULL
        )""",
    ),
    (
        "ALTER TABLE tasks ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0",
    ),
    (
        """CREATE TABLE IF NOT EXISTS repository_associations (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces(id),
            full_name TEXT NOT NULL,
            default_branch TEXT NOT NULL,
            branch TEXT NOT NULL,
            local_path TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(workspace_id, full_name)
        )""",
    ),
    (
        """CREATE TABLE IF NOT EXISTS investigations (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces(id),
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS investigation_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            investigation_id TEXT NOT NULL REFERENCES investigations(id),
            kind TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
    ),
    (
        """CREATE TABLE IF NOT EXISTS patch_revisions (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL REFERENCES tasks(id),
            workspace_id TEXT NOT NULL REFERENCES workspaces(id),
            base_revision TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            diff_text TEXT NOT NULL,
            approval_status TEXT NOT NULL,
            approved_by TEXT,
            approved_at TEXT,
            applied_status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(task_id, sha256)
        )""",
        """CREATE TABLE IF NOT EXISTS verification_results (
            id TEXT PRIMARY KEY,
            patch_id TEXT NOT NULL REFERENCES patch_revisions(id),
            status TEXT NOT NULL,
            command TEXT NOT NULL,
            exit_code INTEGER,
            output TEXT,
            created_at TEXT NOT NULL
        )""",
    ),
    (
        """CREATE TABLE IF NOT EXISTS verification_requests (
            id TEXT PRIMARY KEY,
            patch_id TEXT NOT NULL REFERENCES patch_revisions(id),
            command TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS verification_requests_status_created "
        "ON verification_requests(status, created_at)",
    ),
    (
        "ALTER TABLE verification_results "
        "ADD COLUMN source_actor TEXT NOT NULL DEFAULT 'untrusted-store'",
    ),
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, data_dir: Path, database_path: Path, workspaces_dir: Path) -> None:
        self.data_dir = data_dir.resolve()
        self.database_path = database_path
        self.workspaces_dir = workspaces_dir

    def initialize(self) -> None:
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.workspaces_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._artifact_staging_root()
        if (
            self.workspaces_dir.is_symlink()
            or self.workspaces_dir.resolve().parent != self.data_dir
        ):
            raise RuntimeError(
                "Workspace storage must be a direct child of the configured data directory"
            )
        if self.database_path.is_symlink() or self.database_path.parent.resolve() != self.data_dir:
            raise RuntimeError(
                "Database storage must be a regular file in the configured data directory"
            )
        with self._connect() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise RuntimeError("Database schema is newer than this application supports")
            for index in range(version, len(MIGRATIONS)):
                connection.execute("BEGIN IMMEDIATE")
                try:
                    for statement in MIGRATIONS[index]:
                        if statement.startswith("ALTER TABLE "):
                            _, _, table, _, _, column, *_ = statement.split()
                            columns = {
                                row["name"]
                                for row in connection.execute(
                                    f"PRAGMA table_info({table})"
                                )
                            }
                            if column in columns:
                                continue
                        connection.execute(statement)
                    connection.execute(f"PRAGMA user_version = {index + 1}")
                    connection.commit()
                except sqlite3.Error:
                    connection.rollback()
                    raise

    def issue_worker_fencing_token(self, worker_id: str) -> int:
        if not worker_id or len(worker_id) > 128:
            raise ValueError("Invalid worker ID")
        now = _now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT fencing_token FROM worker_fencing_tokens WHERE worker_id = ?",
                (worker_id,),
            ).fetchone()
            token = 1 if row is None else int(row["fencing_token"]) + 1
            connection.execute(
                """
                INSERT INTO worker_fencing_tokens(worker_id, fencing_token, issued_at)
                VALUES (?, ?, ?)
                ON CONFLICT(worker_id) DO UPDATE SET
                    fencing_token = excluded.fencing_token,
                    issued_at = excluded.issued_at
                """,
                (worker_id, token, now),
            )
            connection.commit()
        return token

    def assert_worker_fencing_token(self, worker_id: str, fencing_token: int) -> bool:
        if fencing_token < 1:
            return False
        with self._connect() as connection:
            row = connection.execute(
                "SELECT fencing_token FROM worker_fencing_tokens WHERE worker_id = ?",
                (worker_id,),
            ).fetchone()
        return row is not None and int(row["fencing_token"]) == fencing_token

    def retry_task_after_worker_error(
        self,
        task_id: UUID,
        worker_id: str,
        *,
        max_retries: int = 2,
    ) -> bool:
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            lease = connection.execute(
                "SELECT worker_id, lease_expires_at FROM task_leases WHERE task_id = ?",
                (str(task_id),),
            ).fetchone()
            if lease is None or lease["worker_id"] != worker_id:
                connection.rollback()
                return False
            if lease["lease_expires_at"] <= _now():
                connection.rollback()
                return False
            row = connection.execute(
                "SELECT status, retry_count, cancel_requested_at FROM tasks WHERE id = ?",
                (str(task_id),),
            ).fetchone()
            if row is None:
                connection.rollback()
                return False
            if row["cancel_requested_at"] is not None:
                connection.rollback()
                return False
            retry_count = int(row["retry_count"])
            if retry_count >= max_retries:
                connection.rollback()
                return False
            connection.execute(
                "UPDATE tasks SET status = ?, retry_count = ?, updated_at = ? WHERE id = ?",
                (
                    TaskStatus.QUEUED.value,
                    retry_count + 1,
                    _now(),
                    str(task_id),
                ),
            )
            connection.execute(
                "DELETE FROM task_leases WHERE task_id = ?", (str(task_id),)
            )
            now = _now()
            self._event(
                connection,
                task_id,
                "task_requeued",
                "Transient worker failure; task requeued",
                {"retry_count": str(retry_count + 1)},
            )
            self._audit(connection, task_id, "task_requeued", "recorded", now)
            connection.commit()
        return True

    def consume_rate_limit(
        self,
        *,
        scope: str,
        identity_key: str,
        limit: int,
        window_seconds: int,
        now: str | None = None,
    ) -> tuple[bool, int]:
        if limit < 1 or window_seconds < 1:
            raise ValueError("Rate-limit values must be positive")
        current = datetime.fromisoformat(now) if now is not None else datetime.now(UTC)
        cutoff = (current - timedelta(seconds=window_seconds)).isoformat()
        current_text = current.isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM rate_limit_events "
                "WHERE scope = ? AND identity_key = ? AND occurred_at <= ?",
                (scope, identity_key, cutoff),
            )
            count = connection.execute(
                "SELECT COUNT(*) AS count FROM rate_limit_events "
                "WHERE scope = ? AND identity_key = ?",
                (scope, identity_key),
            ).fetchone()["count"]
            if count >= limit:
                oldest = connection.execute(
                    "SELECT occurred_at FROM rate_limit_events "
                    "WHERE scope = ? AND identity_key = ? "
                    "ORDER BY occurred_at LIMIT 1",
                    (scope, identity_key),
                ).fetchone()["occurred_at"]
                retry_at = datetime.fromisoformat(oldest) + timedelta(seconds=window_seconds)
                retry_after = max(1, int((retry_at - current).total_seconds()))
                connection.commit()
                return False, retry_after
            connection.execute(
                "INSERT INTO rate_limit_events(scope, identity_key, occurred_at) "
                "VALUES (?, ?, ?)",
                (scope, identity_key, current_text),
            )
            connection.commit()
            return True, 0

    def reconcile_stale_task_leases(self, *, now: str | None = None) -> int:
        current_time = datetime.fromisoformat(now) if now is not None else datetime.now(UTC)
        current = current_time.isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """
                SELECT l.task_id, t.status
                FROM task_leases l JOIN tasks t ON t.id = l.task_id
                WHERE l.lease_expires_at <= ?
                """,
                (current,),
            ).fetchall()
            for row in rows:
                task_id = UUID(row["task_id"])
                task_status = TaskStatus(row["status"])
                connection.execute(
                    "DELETE FROM task_leases WHERE task_id = ?",
                    (str(task_id),),
                )
                if task_status in {
                    TaskStatus.STARTING,
                    TaskStatus.RUNNING,
                    TaskStatus.VERIFYING,
                }:
                    self._apply_transition(
                        connection,
                        task_id,
                        task_status,
                        TaskStatus.FAILED,
                        "Worker lease expired before task completion",
                        {"recovery": "expired_lease"},
                    )
            connection.commit()
        return len(rows)

    def expired_task_agent_server_ids(self, *, now: str | None = None) -> list[str]:
        current_time = datetime.fromisoformat(now) if now is not None else datetime.now(UTC)
        current = current_time.isoformat()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT e.metadata_json
                FROM task_events e
                JOIN task_leases l ON l.task_id = e.task_id
                WHERE l.lease_expires_at <= ? AND e.kind = 'agent_server_started'
                ORDER BY e.id
                """,
                (current,),
            ).fetchall()
        container_ids: list[str] = []
        seen: set[str] = set()
        for row in rows:
            metadata = json.loads(row["metadata_json"])
            container_id = metadata.get("container_id")
            if (
                not isinstance(container_id, str)
                or len(container_id) != 64
                or any(character not in "0123456789abcdef" for character in container_id)
            ):
                raise RuntimeError("Stored Agent Server container reference is invalid")
            if container_id not in seen:
                seen.add(container_id)
                container_ids.append(container_id)
        return container_ids

    def heartbeat_worker(
        self, worker_id: str, *, status: str, detail: str | None = None
    ) -> None:
        if status not in {"ready", "busy", "degraded", "stopping"}:
            raise ValueError("Invalid worker heartbeat status")
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO worker_heartbeats(worker_id, heartbeat_at, status, detail)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(worker_id) DO UPDATE SET
                    heartbeat_at = excluded.heartbeat_at,
                    status = excluded.status,
                    detail = excluded.detail
                """,
                (worker_id, _now(), status, detail),
            )

    def worker_is_available(self, *, max_age_seconds: int = 15) -> bool:
        cutoff = (datetime.now(UTC) - timedelta(seconds=max_age_seconds)).isoformat()
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM worker_heartbeats
                WHERE heartbeat_at >= ? AND status IN ('ready', 'busy')
                LIMIT 1
                """,
                (cutoff,),
            ).fetchone()
        return row is not None

    def database_is_available(self) -> bool:
        with self._connect() as connection:
            row = connection.execute("PRAGMA integrity_check").fetchone()
            return row is not None and str(row[0]).lower() == "ok"

    def active_execution_count(self) -> int:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) FROM tasks
                WHERE status IN ('queued','starting','running','verifying')
                """
            ).fetchone()
            return int(row[0]) if row is not None else 0

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def create_auth_session(self, token_hash: str, created_at: str, expires_at: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM auth_sessions WHERE expires_at <= ?", (created_at,)
            )
            connection.execute(
                "INSERT INTO auth_sessions(token_hash, created_at, expires_at) VALUES (?, ?, ?)",
                (token_hash, created_at, expires_at),
            )

    def has_auth_session(self, token_hash: str, now: str) -> bool:
        with self._connect() as connection:
            connection.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now,))
            return (
                connection.execute(
                    "SELECT 1 FROM auth_sessions WHERE token_hash = ? AND expires_at > ?",
                    (token_hash, now),
                ).fetchone()
                is not None
            )

    def delete_auth_session(self, token_hash: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (token_hash,))

    def create_workspace(self, name: str) -> Workspace:
        workspace_id = uuid4()
        path = self.workspaces_dir / str(workspace_id)
        path.mkdir(mode=0o700)
        created_at = _now()
        try:
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO workspaces(id, name, path, created_at) VALUES (?, ?, ?, ?)",
                    (str(workspace_id), name, str(path), created_at),
                )
        except sqlite3.Error:
            path.rmdir()
            raise
        return Workspace(id=workspace_id, name=name, created_at=created_at, task_count=0)

    def list_workspaces(self) -> list[Workspace]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT w.id, w.name, w.created_at, COUNT(t.id) AS task_count
                FROM workspaces w LEFT JOIN tasks t ON t.workspace_id = w.id
                GROUP BY w.id ORDER BY w.created_at DESC
                """
            ).fetchall()
        return [
            Workspace(
                id=UUID(row["id"]),
                name=row["name"],
                created_at=row["created_at"],
                task_count=row["task_count"],
            )
            for row in rows
        ]

    def get_workspace(self, workspace_id: UUID) -> Workspace | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT w.id, w.name, w.created_at, COUNT(t.id) AS task_count
                FROM workspaces w LEFT JOIN tasks t ON t.workspace_id = w.id
                WHERE w.id = ? GROUP BY w.id
                """,
                (str(workspace_id),),
            ).fetchone()
        if row is None:
            return None
        return Workspace(
            id=UUID(row["id"]),
            name=row["name"],
            created_at=row["created_at"],
            task_count=row["task_count"],
        )

    def associate_repository(
        self,
        workspace_id: UUID,
        full_name: str,
        default_branch: str,
        branch: str,
    ) -> RepositoryAssociation:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", full_name):
            raise ValueError("Invalid repository full name")
        if (
            not re.fullmatch(r"[A-Za-z0-9_./-]+", branch)
            or ".." in branch
            or branch.startswith("/")
            or branch.startswith("-")
        ):
            raise ValueError("Invalid branch name")
        if not re.fullmatch(r"[A-Za-z0-9_./-]+", default_branch):
            raise ValueError("Invalid default branch")
        workspace = self.get_workspace(workspace_id)
        if workspace is None:
            raise LookupError("Workspace not found")
        association_id = uuid4()
        now = _now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO repository_associations(
                    id, workspace_id, full_name, default_branch, branch, local_path, created_at
                ) VALUES (?, ?, ?, ?, ?, NULL, ?)
                ON CONFLICT(workspace_id, full_name) DO UPDATE SET
                    default_branch = excluded.default_branch,
                    branch = excluded.branch
                """,
                (
                    str(association_id),
                    str(workspace_id),
                    full_name,
                    default_branch,
                    branch,
                    now,
                ),
            )
        return self.get_repository_association(workspace_id, full_name)

    def get_repository_association(
        self,
        workspace_id: UUID,
        full_name: str,
    ) -> RepositoryAssociation:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, workspace_id, full_name, default_branch, branch, local_path, created_at
                FROM repository_associations
                WHERE workspace_id = ? AND full_name = ?
                """,
                (str(workspace_id), full_name),
            ).fetchone()
        if row is None:
            raise LookupError("Repository association not found")
        return RepositoryAssociation(
            id=UUID(row["id"]),
            workspace_id=UUID(row["workspace_id"]),
            full_name=row["full_name"],
            default_branch=row["default_branch"],
            branch=row["branch"],
            local_path=row["local_path"],
            created_at=row["created_at"],
        )

    def set_repository_local_path(
        self,
        workspace_id: UUID,
        full_name: str,
        local_path: Path,
    ) -> RepositoryAssociation:
        with self._connect() as connection:
            connection.execute(
                "UPDATE repository_associations SET local_path = ? "
                "WHERE workspace_id = ? AND full_name = ?",
                (str(local_path), str(workspace_id), full_name),
            )
        return self.get_repository_association(workspace_id, full_name)

    def list_repository_associations(self, workspace_id: UUID) -> list[RepositoryAssociation]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, workspace_id, full_name, default_branch, branch, local_path, created_at
                FROM repository_associations
                WHERE workspace_id = ? ORDER BY created_at DESC
                """,
                (str(workspace_id),),
            ).fetchall()
        return [
            RepositoryAssociation(
                id=UUID(row["id"]),
                workspace_id=UUID(row["workspace_id"]),
                full_name=row["full_name"],
                default_branch=row["default_branch"],
                branch=row["branch"],
                local_path=row["local_path"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def create_investigation(
        self,
        workspace_id: UUID,
        title: str,
        description: str,
    ) -> Investigation:
        workspace = self.get_workspace(workspace_id)
        if workspace is None:
            raise LookupError("Workspace not found")
        investigation_id = uuid4()
        now = _now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO investigations(
                    id, workspace_id, title, description, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'open', ?, ?)
                """,
                (str(investigation_id), str(workspace_id), title, description, now, now),
            )
            connection.execute(
                """
                INSERT INTO investigation_events(investigation_id, kind, message, created_at)
                VALUES (?, 'investigation_opened', 'Investigation created', ?)
                """,
                (str(investigation_id), now),
            )
        return self.get_investigation(investigation_id)

    def get_investigation(self, investigation_id: UUID) -> Investigation:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, workspace_id, title, description, status, created_at, updated_at
                FROM investigations WHERE id = ?
                """,
                (str(investigation_id),),
            ).fetchone()
        if row is None:
            raise LookupError("Investigation not found")
        return Investigation(
            id=UUID(row["id"]),
            workspace_id=UUID(row["workspace_id"]),
            title=row["title"],
            description=row["description"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_investigations(self, workspace_id: UUID | None = None) -> list[Investigation]:
        with self._connect() as connection:
            if workspace_id is None:
                rows = connection.execute(
                    """
                    SELECT id, workspace_id, title, description, status, created_at, updated_at
                    FROM investigations ORDER BY created_at DESC
                    """
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT id, workspace_id, title, description, status, created_at, updated_at
                    FROM investigations WHERE workspace_id = ? ORDER BY created_at DESC
                    """,
                    (str(workspace_id),),
                ).fetchall()
        return [
            Investigation(
                id=UUID(row["id"]),
                workspace_id=UUID(row["workspace_id"]),
                title=row["title"],
                description=row["description"],
                status=row["status"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def create_patch(
        self,
        task_id: UUID,
        base_revision: str,
        diff_text: str,
    ) -> PatchRevision:
        if "\x00" in diff_text:
            raise ValueError("Patch contains a null byte")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT workspace_id FROM tasks WHERE id = ?", (str(task_id),)
            ).fetchone()
        if row is None:
            raise LookupError("Task not found")
        digest = hashlib.sha256(diff_text.encode("utf-8")).hexdigest()
        patch_id = uuid4()
        now = _now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO patch_revisions(
                    id, task_id, workspace_id, base_revision, sha256, diff_text,
                    approval_status, approved_by, approved_at, applied_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, 'not_applied', ?)
                ON CONFLICT(task_id, sha256) DO NOTHING
                """,
                (
                    str(patch_id),
                    str(task_id),
                    row["workspace_id"],
                    base_revision,
                    digest,
                    diff_text,
                    now,
                ),
            )
            existing = connection.execute(
                "SELECT id, base_revision FROM patch_revisions "
                "WHERE task_id = ? AND sha256 = ?",
                (str(task_id), digest),
            ).fetchone()
        if existing is None:
            raise RuntimeError("Patch revision could not be persisted")
        if existing["base_revision"] != base_revision:
            raise ValueError(
                "Patch digest is already recorded against a different base revision"
            )
        return self.get_patch(UUID(existing["id"]))

    def get_patch(self, patch_id: UUID) -> PatchRevision:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, task_id, workspace_id, base_revision, sha256, diff_text,
                       approval_status, approved_by, approved_at, applied_status, created_at
                FROM patch_revisions WHERE id = ?
                """,
                (str(patch_id),),
            ).fetchone()
        if row is None:
            raise LookupError("Patch not found")
        return PatchRevision(
            id=UUID(row["id"]),
            task_id=UUID(row["task_id"]),
            workspace_id=UUID(row["workspace_id"]),
            base_revision=row["base_revision"],
            sha256=row["sha256"],
            diff_text=row["diff_text"],
            approval_status=row["approval_status"],
            approved_by=row["approved_by"],
            approved_at=row["approved_at"],
            applied_status=row["applied_status"],
            created_at=row["created_at"],
        )

    def list_patches(self, task_id: UUID) -> list[PatchRevision]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, task_id, workspace_id, base_revision, sha256, diff_text,
                       approval_status, approved_by, approved_at, applied_status, created_at
                FROM patch_revisions WHERE task_id = ? ORDER BY created_at DESC
                """,
                (str(task_id),),
            ).fetchall()
        return [self.get_patch(UUID(row["id"])) for row in rows]

    def approve_patch(
        self,
        patch_id: UUID,
        decision: str,
        actor: str = "authenticated-local-operator",
    ) -> PatchRevision:
        if decision not in {"approved", "rejected"}:
            raise ValueError("Approval decision must be approved or rejected")
        patch = self.get_patch(patch_id)
        if patch.applied_status not in {"not_applied"}:
            raise ValueError("Applied patches cannot change approval")
        now = _now()
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE patch_revisions
                SET approval_status = ?, approved_by = ?, approved_at = ?
                WHERE id = ?
                """,
                (
                    decision,
                    actor,
                    now,
                    str(patch_id),
                ),
            )
            self._event(
                connection,
                patch.task_id,
                f"patch_{decision}",
                f"Patch revision was {decision} by the authenticated local operator",
                {"patch_id": str(patch_id), "sha256": patch.sha256},
            )
            self._audit(
                connection,
                patch.task_id,
                f"patch_{decision}",
                "recorded",
                now,
                actor=actor,
            )
        return self.get_patch(patch_id)

    def apply_patch(self, patch_id: UUID) -> PatchRevision:
        patch = self.get_patch(patch_id)
        if patch.applied_status != "not_applied":
            raise ValueError("Patch has already been applied or cancelled")
        if patch.approval_status != "approved":
            raise PermissionError("Patch requires approved digest-bound human approval")
        now = _now()
        with self._connect() as connection:
            connection.execute(
                "UPDATE patch_revisions SET applied_status = 'worker_pending' WHERE id = ?",
                (str(patch_id),),
            )
            self._event(
                connection,
                patch.task_id,
                "patch_application_queued",
                "Approved patch application was queued for the trusted worker",
                {"patch_id": str(patch_id), "sha256": patch.sha256},
            )
            self._audit(
                connection,
                patch.task_id,
                "patch_application_queued",
                "recorded",
                now,
                actor="authenticated-local-operator",
            )
        return self.get_patch(patch_id)

    def list_worker_pending_patches(self) -> list[PatchRevision]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id FROM patch_revisions
                WHERE approval_status = 'approved' AND applied_status = 'worker_pending'
                ORDER BY created_at
                """
            ).fetchall()
        return [self.get_patch(UUID(row["id"])) for row in rows]

    def mark_patch_applied(
        self,
        patch_id: UUID,
        worker_id: str,
        changed_files: list[str],
    ) -> PatchRevision:
        patch = self.get_patch(patch_id)
        now = _now()
        with self._connect() as connection:
            connection.execute(
                "UPDATE patch_revisions SET applied_status = 'applied' WHERE id = ?",
                (str(patch_id),),
            )
            self._event(
                connection,
                patch.task_id,
                "patch_applied",
                "Approved patch was applied inside the managed workspace",
                {
                    "patch_id": str(patch_id),
                    "worker_id": worker_id,
                    "changed_files": ",".join(changed_files),
                },
            )
            self._audit(
                connection,
                patch.task_id,
                "patch_applied",
                "recorded",
                now,
                actor="trusted-worker",
            )
        return self.get_patch(patch_id)

    def mark_patch_application_failed(
        self,
        patch_id: UUID,
        worker_id: str,
        reason: str,
    ) -> PatchRevision:
        patch = self.get_patch(patch_id)
        now = _now()
        with self._connect() as connection:
            connection.execute(
                "UPDATE patch_revisions SET applied_status = 'failed' WHERE id = ?",
                (str(patch_id),),
            )
            self._event(
                connection,
                patch.task_id,
                "patch_application_failed",
                "Approved patch application failed inside the managed workspace",
                {"patch_id": str(patch_id), "worker_id": worker_id, "reason": reason[:500]},
            )
            self._audit(
                connection,
                patch.task_id,
                "patch_application_failed",
                "recorded",
                now,
                actor="trusted-worker",
            )
        return self.get_patch(patch_id)

    def record_verification(
        self,
        patch_id: UUID,
        status: str,
        command: str,
        exit_code: int | None,
        output: str | None,
        worker_id: str | None = None,
    ) -> VerificationResult:
        if status not in {"PASS", "FAIL", "TIMEOUT", "CANCELLED", "BLOCKED"}:
            raise ValueError("Invalid verification status")
        if len(command) > 2000:
            raise ValueError("Verification command is too long")
        if output is not None and len(output) > 100_000:
            raise ValueError("Verification output is too large")
        if self.get_patch(patch_id).id != patch_id:
            raise LookupError("Patch not found")
        verification_id = uuid4()
        now = _now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO verification_results(
                    id, patch_id, status, command, exit_code, output, source_actor, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(verification_id),
                    str(patch_id),
                    status,
                    command,
                    exit_code,
                    output,
                    "trusted-worker" if worker_id else "untrusted-store",
                    now,
                ),
            )
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, patch_id, status, command, exit_code, output,
                       source_actor, created_at
                FROM verification_results WHERE id = ?
                """,
                (str(verification_id),),
            ).fetchone()
        return VerificationResult(
            id=UUID(row["id"]),
            patch_id=UUID(row["patch_id"]),
            status=row["status"],
            command=row["command"],
            exit_code=row["exit_code"],
            output=row["output"],
            source_actor=row["source_actor"],
            created_at=row["created_at"],
        )

    def list_verifications(self, patch_id: UUID) -> list[VerificationResult]:
        self.get_patch(patch_id)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, patch_id, status, command, exit_code, output,
                       source_actor, created_at
                FROM verification_results WHERE patch_id = ? ORDER BY created_at DESC
                """,
                (str(patch_id),),
            ).fetchall()
        return [
            VerificationResult(
                id=UUID(row["id"]),
                patch_id=UUID(row["patch_id"]),
                status=row["status"],
                command=row["command"],
                exit_code=row["exit_code"],
                output=row["output"],
                source_actor=row["source_actor"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def create_verification_request(
        self,
        patch_id: UUID,
        command: str,
    ) -> dict[str, str]:
        patch = self.get_patch(patch_id)
        if patch.applied_status not in {"not_applied", "applied"}:
            raise ValueError(
                "Verification can only be requested for a patch awaiting or "
                "completing application"
            )
        if len(command) < 1 or len(command) > 2000:
            raise ValueError("Verification command must contain 1 to 2000 characters")
        request_id = uuid4()
        now = _now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO verification_requests(id, patch_id, command, status, created_at)
                VALUES (?, ?, ?, 'pending', ?)
                """,
                (str(request_id), str(patch_id), command, now),
            )
            self._event(
                connection,
                patch.task_id,
                "verification_requested",
                "Worker verification request was persisted",
                {"patch_id": str(patch_id), "command": command[:500]},
            )
        return {
            "id": str(request_id),
            "patch_id": str(patch_id),
            "command": command,
            "status": "pending",
            "created_at": now,
        }

    def list_pending_verification_requests(self) -> list[dict[str, str]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, patch_id, command, status, created_at
                FROM verification_requests
                WHERE status = 'pending'
                ORDER BY created_at
                """
            ).fetchall()
        return [
            {
                "id": str(row["id"]),
                "patch_id": str(row["patch_id"]),
                "command": str(row["command"]),
                "status": str(row["status"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]

    def mark_verification_request_running(self, request_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE verification_requests SET status = 'running' "
                "WHERE id = ? AND status = 'pending'",
                (request_id,),
            )
            return cursor.rowcount == 1

    def mark_verification_request_finished(self, request_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE verification_requests SET status = 'finished' WHERE id = ?",
                (request_id,),
            )

    def create_blocked_task(self, workspace_id: UUID, prompt: str, reason: str) -> Task:
        task_id = uuid4()
        now = _now()
        with self._connect() as connection:
            workspace = connection.execute(
                "SELECT id FROM workspaces WHERE id = ?", (str(workspace_id),)
            ).fetchone()
            if workspace is None:
                raise LookupError("Workspace not found")
            connection.execute(
                """
                INSERT INTO tasks(
                    id, workspace_id, prompt, status, outcome, error, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, NULL, ?, ?, ?)
                """,
                (
                    str(task_id),
                    str(workspace_id),
                    prompt,
                    TaskStatus.BLOCKED.value,
                    reason,
                    now,
                    now,
                ),
            )
            self._event(connection, task_id, "task_blocked", reason, {"status": "blocked"})
        task = self.get_task(task_id)
        if task is None:
            raise RuntimeError("Persisted task could not be loaded")
        return task

    def find_task_by_idempotency_key(self, idempotency_key: str) -> Task | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id FROM tasks WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        if row is None:
            return None
        return self.get_task(UUID(row["id"]))

    def create_queued_task(
        self,
        workspace_id: UUID,
        prompt: str,
        *,
        idempotency_key: str | None = None,
    ) -> Task:
        if idempotency_key is not None:
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", idempotency_key):
                raise ValueError("Invalid idempotency key")
        task_id = uuid4()
        now = _now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if idempotency_key is not None:
                existing = connection.execute(
                    "SELECT id FROM tasks WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if existing is not None:
                    connection.commit()
                    existing_task = self.get_task(UUID(existing["id"]))
                    if existing_task is None:
                        raise RuntimeError("Idempotent task could not be loaded")
                    return existing_task
            if connection.execute(
                "SELECT 1 FROM workspaces WHERE id = ?", (str(workspace_id),)
            ).fetchone() is None:
                raise LookupError("Workspace not found")
            connection.execute(
                """
                INSERT INTO tasks(
                    id, workspace_id, prompt, status, outcome, error, created_at, updated_at,
                    idempotency_key
                )
                VALUES (?, ?, ?, ?, NULL, NULL, ?, ?, ?)
                """,
                (
                    str(task_id),
                    str(workspace_id),
                    prompt,
                    TaskStatus.QUEUED.value,
                    now,
                    now,
                    idempotency_key,
                ),
            )
            self._event(
                connection,
                task_id,
                "task_queued",
                "Task queued for the local OpenHands worker",
                {"status": TaskStatus.QUEUED.value},
            )
            self._audit(connection, task_id, "task_queued", "recorded", now)
        task = self.get_task(task_id)
        if task is None:
            raise RuntimeError("Persisted task could not be loaded")
        return task

    def claim_next_queued_task(
        self,
        worker_id: str | None = None,
        *,
        lease_ttl_seconds: int = 300,
    ) -> Task | None:
        if worker_id is not None and lease_ttl_seconds <= 0:
            raise ValueError("Task lease TTL must be positive")
        current = datetime.now(UTC)
        current_text = current.isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT id, status FROM tasks WHERE status = ? "
                "ORDER BY rowid LIMIT 1",
                (TaskStatus.QUEUED.value,),
            ).fetchone()
            if row is None:
                return None
            task_id = UUID(row["id"])
            current_worker = worker_id or "local-openhands"
            self._apply_transition(
                connection,
                task_id,
                TaskStatus(row["status"]),
                TaskStatus.STARTING,
                "Local OpenHands worker claimed task",
                {"worker": current_worker},
            )
            if worker_id is not None:
                lease_until = current + timedelta(seconds=lease_ttl_seconds)
                connection.execute(
                    """
                    INSERT INTO task_leases(
                        task_id, worker_id, acquired_at, heartbeat_at, lease_expires_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        str(task_id),
                        worker_id,
                        current_text,
                        current_text,
                        lease_until.isoformat(),
                    ),
                )
        task = self.get_task(task_id)
        if task is None:
            raise RuntimeError("Claimed task could not be loaded")
        return task

    def acquire_task_lease(
        self,
        task_id: UUID,
        worker_id: str,
        *,
        ttl_seconds: int,
        now: str | None = None,
    ) -> bool:
        if ttl_seconds <= 0:
            raise ValueError("Task lease TTL must be positive")
        current_time = datetime.fromisoformat(now) if now is not None else datetime.now(UTC)
        lease_until = (current_time + timedelta(seconds=ttl_seconds)).isoformat()
        current = current_time.isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT worker_id, lease_expires_at FROM task_leases WHERE task_id = ?",
                (str(task_id),),
            ).fetchone()
            if existing is not None and existing["lease_expires_at"] > current:
                return False
            connection.execute(
                """
                INSERT INTO task_leases(
                    task_id, worker_id, acquired_at, heartbeat_at, lease_expires_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    worker_id = excluded.worker_id,
                    acquired_at = excluded.acquired_at,
                    heartbeat_at = excluded.heartbeat_at,
                    lease_expires_at = excluded.lease_expires_at
                """,
                (
                    str(task_id),
                    worker_id,
                    current,
                    current,
                    lease_until,
                ),
            )
        return True

    def heartbeat_task_lease(
        self,
        task_id: UUID,
        worker_id: str,
        *,
        ttl_seconds: int,
        now: str | None = None,
    ) -> bool:
        if ttl_seconds <= 0:
            raise ValueError("Task lease TTL must be positive")
        current_time = datetime.fromisoformat(now) if now is not None else datetime.now(UTC)
        current = current_time.isoformat()
        lease_until = (current_time + timedelta(seconds=ttl_seconds)).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT worker_id, heartbeat_at, lease_expires_at
                FROM task_leases WHERE task_id = ?
                """,
                (str(task_id),),
            ).fetchone()
            if row is None:
                return False
            if row["worker_id"] != worker_id:
                return False
            if row["heartbeat_at"] >= current:
                return False
            if row["lease_expires_at"] <= current:
                connection.execute(
                    "DELETE FROM task_leases WHERE task_id = ?",
                    (str(task_id),),
                )
                return False
            connection.execute(
                """
                UPDATE task_leases
                SET heartbeat_at = ?, lease_expires_at = ?
                WHERE task_id = ? AND worker_id = ?
                """,
                (current, lease_until, str(task_id), worker_id),
            )
        return True

    def release_task_lease(self, task_id: UUID, worker_id: str) -> bool:
        with self._connect() as connection:
            deleted = connection.execute(
                "DELETE FROM task_leases WHERE task_id = ? AND worker_id = ?",
                (str(task_id), worker_id),
            )
        return deleted.rowcount > 0

    def assert_task_lease(self, task_id: UUID, worker_id: str) -> None:
        now = _now()
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM task_leases
                WHERE task_id = ? AND worker_id = ? AND lease_expires_at > ?
                """,
                (str(task_id), worker_id, now),
            ).fetchone()
        if row is None:
            raise PermissionError("Worker no longer owns the task lease")

    def record_task_event(
        self,
        task_id: UUID,
        kind: str,
        message: str,
        metadata: dict[str, str] | None = None,
        *,
        worker_id: str | None = None,
    ) -> None:
        with self._connect() as connection:
            if worker_id is not None:
                connection.execute("BEGIN IMMEDIATE")
                if connection.execute(
                    """
                    SELECT 1 FROM task_leases
                    WHERE task_id = ? AND worker_id = ? AND lease_expires_at > ?
                    """,
                    (str(task_id), worker_id, _now()),
                ).fetchone() is None:
                    raise PermissionError("Worker no longer owns the task lease")
            if connection.execute(
                "SELECT 1 FROM tasks WHERE id = ?", (str(task_id),)
            ).fetchone() is None:
                raise LookupError("Task not found")
            self._event(connection, task_id, kind, message, metadata or {})

    def get_workspace_directory(self, workspace_id: UUID) -> Path:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT path FROM workspaces WHERE id = ?", (str(workspace_id),)
            ).fetchone()
        if row is None:
            raise LookupError("Workspace not found")

        expected = self.workspaces_dir / str(workspace_id)
        if (
            self.workspaces_dir.is_symlink()
            or self.workspaces_dir.resolve().parent != self.data_dir
            or row["path"] != str(expected)
            or expected.is_symlink()
        ):
            raise PermissionError("Workspace path is outside managed storage")
        try:
            descriptor = os.open(
                expected,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
            )
        except OSError as error:
            raise PermissionError("Managed workspace is not a real directory") from error
        try:
            if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
                raise PermissionError("Managed workspace is not a real directory")
        finally:
            os.close(descriptor)
        return expected

    def list_workspace_files(self, workspace_id: UUID) -> dict[str, int]:
        root = self.get_workspace_directory(workspace_id)
        root_descriptor = os.open(
            root,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
        )
        files: dict[str, int] = {}
        total_size = 0

        def walk(directory_descriptor: int, prefix: str, depth: int) -> None:
            nonlocal total_size
            if depth > 32:
                raise ValueError("Workspace directory nesting exceeds the safe limit")
            with os.scandir(directory_descriptor) as entries:
                for entry in entries:
                    relative_path = f"{prefix}/{entry.name}" if prefix else entry.name
                    if entry.is_symlink():
                        raise PermissionError("Workspace contains a symbolic link")
                    if entry.is_dir(follow_symlinks=False):
                        child_descriptor = os.open(
                            entry.name,
                            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=directory_descriptor,
                        )
                        try:
                            walk(child_descriptor, relative_path, depth + 1)
                        finally:
                            os.close(child_descriptor)
                    elif entry.is_file(follow_symlinks=False):
                        self._validate_relative_path(relative_path)
                        info = entry.stat(follow_symlinks=False)
                        if info.st_nlink != 1:
                            raise PermissionError("Workspace contains a hard-linked file")
                        size = info.st_size
                        if size > WORKSPACE_FILE_MAX_BYTES:
                            raise ValueError("Workspace file exceeds the safe transfer limit")
                        total_size += size
                        if total_size > WORKSPACE_TOTAL_MAX_BYTES:
                            raise ValueError("Workspace exceeds the safe transfer limit")
                        files[relative_path] = size
                        if len(files) > WORKSPACE_MAX_FILES:
                            raise ValueError("Workspace contains too many files to transfer")
                    else:
                        raise PermissionError("Workspace contains an unsupported file type")

        try:
            walk(root_descriptor, "", 0)
        finally:
            os.close(root_descriptor)
        return files

    def read_workspace_file(self, workspace_id: UUID, relative_path: str) -> bytes:
        descriptor = self._open_workspace_file(workspace_id, relative_path)
        try:
            file_info = os.fstat(descriptor)
            if (
                not stat.S_ISREG(file_info.st_mode)
                or file_info.st_nlink != 1
                or file_info.st_size > WORKSPACE_FILE_MAX_BYTES
            ):
                raise ValueError("Workspace file exceeds the safe transfer limit")
            content = bytearray()
            while chunk := os.read(descriptor, 64 * 1024):
                content.extend(chunk)
                if len(content) > WORKSPACE_FILE_MAX_BYTES:
                    raise ValueError("Workspace file exceeds the safe transfer limit")
            return bytes(content)
        finally:
            os.close(descriptor)

    def verify_workspace_files(
        self,
        workspace_id: UUID,
        expected: dict[str, bytes],
    ) -> dict[str, str]:
        if not expected:
            raise ValueError("No workspace output files were provided for verification")
        verified: dict[str, str] = {}
        for relative_path, content in expected.items():
            normalized_path = self._validate_relative_path(relative_path)
            if len(content) > WORKSPACE_FILE_MAX_BYTES:
                raise ValueError("Workspace file exceeds the safe transfer limit")
            current = self.read_workspace_file(workspace_id, normalized_path)
            if current != content:
                raise ValueError(
                    f"Workspace file {normalized_path!r} does not match the verified bytes"
                )
            verified[normalized_path] = hashlib.sha256(content).hexdigest()
        return verified

    def promote_verified_artifacts(
        self,
        task_id: UUID,
        verified_files: dict[str, bytes],
        *,
        worker_id: str | None = None,
    ) -> list[Artifact]:
        if not verified_files:
            raise ValueError("No verified output files are available for promotion")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
        if len(verified_files) > WORKSPACE_MAX_FILES:
            raise ValueError("Workspace contains too many files to promote")
        manifest_files: list[dict[str, str | int]] = []
        normalized_files: dict[str, bytes] = {}
        total_size = 0
        for relative_path, content in verified_files.items():
            normalized_path = self._validate_relative_path(relative_path)
            if normalized_path in normalized_files:
                raise ValueError("Artifact paths must be unique after normalization")
            if len(content) > ARTIFACT_MAX_BYTES:
                raise ValueError("Artifact exceeds the safe preview size limit")
            total_size += len(content)
            if total_size > WORKSPACE_TOTAL_MAX_BYTES:
                raise ValueError("Workspace exceeds the safe transfer limit")
            try:
                content.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ValueError("Artifact is not valid UTF-8 text") from error
            normalized_files[normalized_path] = content
            manifest_files.append(
                {
                    "id": str(uuid4()),
                    "path": normalized_path,
                    "size": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "created_at": _now(),
                }
            )
        self._validate_promotion_paths(normalized_files)

        with self._connect() as connection:
            task_row = connection.execute(
                "SELECT workspace_id, status FROM tasks WHERE id = ?",
                (str(task_id),),
            ).fetchone()
        if task_row is None:
            raise LookupError("Task not found")
        if TaskStatus(task_row["status"]) is not TaskStatus.VERIFYING:
            raise ValueError("Artifacts can only be promoted from a verifying task")
        workspace_id = UUID(task_row["workspace_id"])
        if worker_id is not None:
            self.assert_task_lease(task_id, worker_id)
        workspace_directory = self.get_workspace_directory(workspace_id)
        for relative_path in normalized_files:
            if self._read_file_under(
                workspace_directory, relative_path, ARTIFACT_MAX_BYTES
            ) is not None:
                raise FileExistsError(
                    f"Workspace output already exists: {relative_path}"
                )

        staging_directory = self._artifact_staging_root() / str(task_id)
        if staging_directory.exists() or staging_directory.is_symlink():
            raise FileExistsError("Artifact staging directory already exists")
        staging_directory.mkdir(mode=0o700)
        try:
            for relative_path, content in normalized_files.items():
                self._write_file_under(staging_directory, relative_path, content)
            for item in manifest_files:
                staged = self._read_file_under(
                    staging_directory, str(item["path"]), ARTIFACT_MAX_BYTES
                )
                if staged is None or hashlib.sha256(staged).hexdigest() != item["sha256"]:
                    raise RuntimeError("Staged artifact failed its integrity check")

            manifest_json = json.dumps(
                {
                    "files": manifest_files,
                    "workspace_id": str(workspace_id),
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            with self._connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                task_row = connection.execute(
                    "SELECT status, cancel_requested_at FROM tasks WHERE id = ?",
                    (str(task_id),),
                ).fetchone()
                if task_row is None:
                    raise LookupError("Task not found")
                if TaskStatus(task_row["status"]) is not TaskStatus.VERIFYING:
                    raise ValueError("Artifacts can only be promoted from a verifying task")
                if task_row["cancel_requested_at"] is not None:
                    self._remove_artifact_staging(task_id)
                    return []
                if worker_id is not None and connection.execute(
                    """
                    SELECT 1 FROM task_leases
                    WHERE task_id = ? AND worker_id = ? AND lease_expires_at > ?
                    """,
                    (str(task_id), worker_id, _now()),
                ).fetchone() is None:
                    raise PermissionError("Worker no longer owns the task lease")
                if connection.execute(
                    "SELECT 1 FROM artifact_promotion_journal WHERE task_id = ?",
                    (str(task_id),),
                ).fetchone() is not None:
                    raise RuntimeError("Artifact promotion is already in progress")
                connection.execute(
                    """
                    INSERT INTO artifact_promotion_journal(
                        task_id, workspace_id, worker_id, manifest_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (str(task_id), str(workspace_id), worker_id or "", manifest_json, _now()),
                )
        except (OSError, PermissionError, RuntimeError, sqlite3.Error, ValueError):
            self._remove_artifact_staging(task_id)
            raise

        return self._finish_artifact_promotion(task_id, worker_id=worker_id)

    def reconcile_artifact_promotions(self) -> int:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT j.task_id, t.status, l.lease_expires_at
                FROM artifact_promotion_journal j
                JOIN tasks t ON t.id = j.task_id
                LEFT JOIN task_leases l ON l.task_id = j.task_id
                ORDER BY j.created_at
                """
            ).fetchall()
        recovered = 0
        now = _now()
        for row in rows:
            if row["lease_expires_at"] is not None and row["lease_expires_at"] > now:
                continue
            task_id = UUID(row["task_id"])
            try:
                promoted = self._finish_artifact_promotion(task_id, worker_id=None)
                recovered += bool(promoted)
            except (OSError, RuntimeError, sqlite3.Error, ValueError, LookupError) as error:
                self._rollback_artifact_promotion(task_id)
                task = self.get_task(task_id)
                if task is not None and task.status is TaskStatus.VERIFYING:
                    self.transition_task(task_id, TaskStatus.FAILED)
                    self.record_task_event(
                        task_id,
                        "promotion_recovery_failed",
                        "Artifact promotion could not be recovered; task failed safely",
                        {"error_type": type(error).__name__},
                    )
                    with self._connect() as connection:
                        self._audit(
                            connection,
                            task_id,
                            "promotion_recovery_failed",
                            "recorded",
                            _now(),
                        )

        with self._connect() as connection:
            journaled = {
                row["task_id"]
                for row in connection.execute(
                    "SELECT task_id FROM artifact_promotion_journal"
                )
            }
        staging_root = self._artifact_staging_root()
        for entry in staging_root.iterdir():
            if entry.is_symlink() or not entry.is_dir():
                raise RuntimeError("Artifact staging contains an unsupported file type")
            try:
                task_id = UUID(entry.name)
            except ValueError as error:
                raise RuntimeError("Artifact staging contains an invalid task ID") from error
            if str(task_id) != entry.name:
                raise RuntimeError("Artifact staging contains a non-normalized task ID")
            age_seconds = datetime.now(UTC).timestamp() - entry.stat().st_mtime
            if str(task_id) not in journaled and age_seconds > 3600:
                self._remove_artifact_staging(task_id)
        return recovered

    def _finish_artifact_promotion(
        self, task_id: UUID, *, worker_id: str | None
    ) -> list[Artifact]:
        with self._connect() as connection:
            journal = connection.execute(
                "SELECT * FROM artifact_promotion_journal WHERE task_id = ?",
                (str(task_id),),
            ).fetchone()
        if journal is None:
            task = self.get_task(task_id)
            if task is not None and task.status is TaskStatus.REVIEW:
                return self.list_artifacts(task_id)
            raise LookupError("Artifact promotion journal not found")

        manifest = self._parse_promotion_manifest(
            journal["manifest_json"], UUID(journal["workspace_id"])
        )
        staging_directory = self._artifact_staging_root() / str(task_id)
        workspace_directory = self.get_workspace_directory(UUID(journal["workspace_id"]))
        for item in manifest:
            relative_path = str(item["path"])
            expected_digest = str(item["sha256"])
            expected_size = int(item["size"])
            staged = self._read_file_under(
                staging_directory, relative_path, ARTIFACT_MAX_BYTES
            )
            promoted = self._read_file_under(
                workspace_directory, relative_path, ARTIFACT_MAX_BYTES
            )
            if promoted is not None:
                if (
                    len(promoted) != expected_size
                    or hashlib.sha256(promoted).hexdigest() != expected_digest
                    or staged is not None
                ):
                    raise RuntimeError("Promoted artifact conflicts with its journal")
            else:
                if (
                    staged is None
                    or len(staged) != expected_size
                    or hashlib.sha256(staged).hexdigest() != expected_digest
                ):
                    raise RuntimeError("Staged artifact is missing or failed integrity checks")
                if worker_id is not None:
                    self.assert_task_lease(task_id, worker_id)
                self._move_staged_file(
                    staging_directory, workspace_directory, relative_path
                )
                promoted = self._read_file_under(
                    workspace_directory, relative_path, ARTIFACT_MAX_BYTES
                )
                if (
                    promoted is None
                    or len(promoted) != expected_size
                    or hashlib.sha256(promoted).hexdigest() != expected_digest
                ):
                    raise RuntimeError("Promoted artifact failed its integrity check")

        self._remove_artifact_staging(task_id)
        cancelled = False
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            task = connection.execute(
                "SELECT status, cancel_requested_at FROM tasks WHERE id = ?",
                (str(task_id),),
            ).fetchone()
            if task is None:
                raise LookupError("Task not found")
            if TaskStatus(task["status"]) is not TaskStatus.VERIFYING:
                raise ValueError("Artifact promotion task is no longer verifying")
            if worker_id is not None and connection.execute(
                """
                SELECT 1 FROM task_leases
                WHERE task_id = ? AND worker_id = ? AND lease_expires_at > ?
                """,
                (str(task_id), worker_id, _now()),
            ).fetchone() is None:
                raise PermissionError("Worker no longer owns the task lease")
            if task["cancel_requested_at"] is not None:
                cancelled = True
            else:
                for item in manifest:
                    connection.execute(
                        """
                        INSERT INTO artifacts(
                            id, task_id, workspace_id, relative_path, media_type,
                            size_bytes, sha256, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            item["id"],
                            str(task_id),
                            journal["workspace_id"],
                            item["path"],
                            "text/plain",
                            item["size"],
                            item["sha256"],
                            item["created_at"],
                        ),
                    )
                now = _now()
                connection.execute(
                    "UPDATE tasks SET status = ?, outcome = ?, updated_at = ? WHERE id = ?",
                    (
                        TaskStatus.REVIEW.value,
                        f"Independently verified {len(manifest)} output artifact(s).",
                        now,
                        str(task_id),
                    ),
                )
                self._event(
                    connection,
                    task_id,
                    "artifacts_promoted",
                    "Verified output artifacts were promoted for review",
                    {"count": str(len(manifest))},
                )
                self._audit(connection, task_id, "artifacts_promoted", "recorded", now)
                connection.execute(
                    "DELETE FROM artifact_promotion_journal WHERE task_id = ?",
                    (str(task_id),),
                )
                if worker_id is None:
                    connection.execute(
                        "DELETE FROM task_leases WHERE task_id = ? AND lease_expires_at <= ?",
                        (str(task_id), now),
                    )
                rows = connection.execute(
                    "SELECT * FROM artifacts WHERE task_id = ? ORDER BY created_at, id",
                    (str(task_id),),
                ).fetchall()
        if cancelled:
            self._rollback_artifact_promotion(task_id)
            return []
        return [self._artifact(row) for row in rows]

    def _rollback_artifact_promotion(self, task_id: UUID) -> None:
        with self._connect() as connection:
            journal = connection.execute(
                "SELECT workspace_id, manifest_json FROM artifact_promotion_journal "
                "WHERE task_id = ?",
                (str(task_id),),
            ).fetchone()
        if journal is None:
            self._remove_artifact_staging(task_id)
            return
        manifest = self._parse_promotion_manifest(
            journal["manifest_json"], UUID(journal["workspace_id"])
        )
        workspace_directory = self.get_workspace_directory(UUID(journal["workspace_id"]))
        for item in manifest:
            relative_path = str(item["path"])
            content = self._read_file_under(
                workspace_directory, relative_path, ARTIFACT_MAX_BYTES
            )
            staged = self._read_file_under(
                self._artifact_staging_root() / str(task_id),
                relative_path,
                ARTIFACT_MAX_BYTES,
            )
            if (
                content is not None
                and staged is None
                and len(content) == item["size"]
                and hashlib.sha256(content).hexdigest() == item["sha256"]
            ):
                self._unlink_file_under(workspace_directory, relative_path)
        self._remove_artifact_staging(task_id)
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM artifact_promotion_journal WHERE task_id = ?",
                (str(task_id),),
            )

    @staticmethod
    def _validate_promotion_paths(files: dict[str, bytes]) -> None:
        paths = set(files)
        for path in paths:
            for parent in PurePosixPath(path).parents:
                if parent.as_posix() in paths:
                    raise ValueError("Artifact paths contain a file/directory conflict")

    def _parse_promotion_manifest(
        self, manifest_json: str, workspace_id: UUID
    ) -> list[dict[str, str | int]]:
        try:
            manifest = json.loads(manifest_json)
        except json.JSONDecodeError as error:
            raise RuntimeError("Artifact promotion journal is invalid") from error
        if (
            not isinstance(manifest, dict)
            or manifest.get("workspace_id") != str(workspace_id)
            or not isinstance(manifest.get("files"), list)
            or not manifest["files"]
            or len(manifest["files"]) > WORKSPACE_MAX_FILES
        ):
            raise RuntimeError("Artifact promotion journal is invalid")
        files: list[dict[str, str | int]] = []
        paths: dict[str, bytes] = {}
        total_size = 0
        for item in manifest["files"]:
            if not isinstance(item, dict):
                raise RuntimeError("Artifact promotion journal is invalid")
            path = item.get("path")
            artifact_id = item.get("id")
            size = item.get("size")
            digest = item.get("sha256")
            created_at = item.get("created_at")
            if not isinstance(path, str) or not isinstance(artifact_id, str):
                raise RuntimeError("Artifact promotion journal is invalid")
            if not isinstance(size, int) or size < 0 or size > ARTIFACT_MAX_BYTES:
                raise RuntimeError("Artifact promotion journal is invalid")
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or any(character not in "0123456789abcdef" for character in digest)
                or not isinstance(created_at, str)
            ):
                raise RuntimeError("Artifact promotion journal is invalid")
            self._validate_relative_path(path)
            try:
                UUID(artifact_id)
            except ValueError as error:
                raise RuntimeError("Artifact promotion journal is invalid") from error
            total_size += size
            if total_size > WORKSPACE_TOTAL_MAX_BYTES:
                raise RuntimeError("Artifact promotion journal exceeds safe limits")
            paths[path] = b""
            files.append(
                {
                    "id": artifact_id,
                    "path": path,
                    "size": size,
                    "sha256": digest,
                    "created_at": created_at,
                }
            )
        self._validate_promotion_paths(paths)
        if len(paths) != len(files):
            raise RuntimeError("Artifact promotion journal contains duplicate paths")
        return files

    def _artifact_staging_root(self) -> Path:
        root = self.data_dir / ".artifact-staging"
        root.mkdir(mode=0o700, exist_ok=True)
        if root.is_symlink() or not root.is_dir() or root.resolve().parent != self.data_dir:
            raise RuntimeError("Artifact staging must be a real directory in app storage")
        return root

    def _remove_artifact_staging(self, task_id: UUID) -> None:
        root = self._artifact_staging_root()
        directory = root / str(task_id)
        if directory.is_symlink():
            raise PermissionError("Artifact staging directory must not be a symlink")
        if directory.exists():
            if not directory.is_dir() or directory.resolve().parent != root:
                raise PermissionError("Artifact staging directory is outside app storage")
            shutil.rmtree(directory)

    @staticmethod
    def _open_directory_under(root: Path, parts: tuple[str, ...], *, create: bool) -> int:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        current_fd = os.open(root, flags)
        try:
            for part in parts:
                if create:
                    try:
                        os.mkdir(part, mode=0o700, dir_fd=current_fd)
                    except FileExistsError:
                        pass
                child_fd = os.open(part, flags, dir_fd=current_fd)
                os.close(current_fd)
                current_fd = child_fd
            return current_fd
        except OSError:
            os.close(current_fd)
            raise

    def _write_file_under(self, root: Path, relative_path: str, content: bytes) -> None:
        normalized_path = self._validate_relative_path(relative_path)
        parts = PurePosixPath(normalized_path).parts
        directory_fd = self._open_directory_under(root, parts[:-1], create=True)
        temporary_name = f".devforge-{uuid4().hex}.tmp"
        try:
            file_fd = os.open(
                temporary_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory_fd,
            )
            try:
                view = memoryview(content)
                while view:
                    written = os.write(file_fd, view)
                    view = view[written:]
                os.fsync(file_fd)
            finally:
                os.close(file_fd)
            try:
                os.stat(parts[-1], dir_fd=directory_fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError(f"Staged artifact already exists: {normalized_path}")
            os.rename(
                temporary_name,
                parts[-1],
                src_dir_fd=directory_fd,
                dst_dir_fd=directory_fd,
            )
            os.fsync(directory_fd)
        finally:
            try:
                os.unlink(temporary_name, dir_fd=directory_fd)
            except FileNotFoundError:
                pass
            os.close(directory_fd)

    def _read_file_under(
        self, root: Path, relative_path: str, max_bytes: int
    ) -> bytes | None:
        parts = PurePosixPath(self._validate_relative_path(relative_path)).parts
        try:
            directory_fd = self._open_directory_under(root, parts[:-1], create=False)
        except FileNotFoundError:
            return None
        try:
            try:
                file_fd = os.open(
                    parts[-1],
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                    dir_fd=directory_fd,
                )
            except FileNotFoundError:
                return None
            try:
                info = os.fstat(file_fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise PermissionError("Artifact file must be a regular, unlinked file")
                if info.st_size > max_bytes:
                    raise ValueError("Artifact exceeds the safe size limit")
                content = bytearray()
                while chunk := os.read(file_fd, 64 * 1024):
                    content.extend(chunk)
                    if len(content) > max_bytes:
                        raise ValueError("Artifact exceeds the safe size limit")
                return bytes(content)
            finally:
                os.close(file_fd)
        finally:
            os.close(directory_fd)

    def _move_staged_file(
        self, staging: Path, workspace: Path, relative_path: str
    ) -> None:
        parts = PurePosixPath(self._validate_relative_path(relative_path)).parts
        source_fd = self._open_directory_under(staging, parts[:-1], create=False)
        destination_fd = self._open_directory_under(workspace, parts[:-1], create=True)
        try:
            self._rename_noreplace(
                source_fd,
                parts[-1],
                destination_fd,
                parts[-1],
            )
            os.fsync(source_fd)
            os.fsync(destination_fd)
        finally:
            os.close(source_fd)
            os.close(destination_fd)

    @staticmethod
    def _rename_noreplace(
        source_directory_fd: int,
        source_name: str,
        destination_directory_fd: int,
        destination_name: str,
    ) -> None:
        try:
            renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
        except AttributeError as error:
            raise RuntimeError(
                "Atomic no-replace artifact promotion is not supported on this platform"
            ) from error
        renameat2.argtypes = (
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        )
        renameat2.restype = ctypes.c_int
        result = renameat2(
            source_directory_fd,
            os.fsencode(source_name),
            destination_directory_fd,
            os.fsencode(destination_name),
            1,
        )
        if result == 0:
            return
        error_number = ctypes.get_errno()
        raise OSError(error_number, os.strerror(error_number), destination_name)

    def _unlink_file_under(self, root: Path, relative_path: str) -> None:
        parts = PurePosixPath(self._validate_relative_path(relative_path)).parts
        directory_fd = self._open_directory_under(root, parts[:-1], create=False)
        try:
            info = os.stat(parts[-1], dir_fd=directory_fd, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise PermissionError("Refusing to remove an unsafe artifact file")
            os.unlink(parts[-1], dir_fd=directory_fd)
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)

    def write_workspace_file(
        self, workspace_id: UUID, relative_path: str, content: bytes
    ) -> None:
        normalized_path = self._validate_relative_path(relative_path)
        if len(content) > WORKSPACE_FILE_MAX_BYTES:
            raise ValueError("Workspace file exceeds the safe transfer limit")
        existing_files = self.list_workspace_files(workspace_id)
        previous_size = existing_files.get(normalized_path, 0)
        if normalized_path not in existing_files and len(existing_files) >= WORKSPACE_MAX_FILES:
            raise ValueError("Workspace contains too many files to transfer")
        if (
            sum(existing_files.values()) - previous_size + len(content)
            > WORKSPACE_TOTAL_MAX_BYTES
        ):
            raise ValueError("Workspace exceeds the safe transfer limit")
        root = self.get_workspace_directory(workspace_id)
        directory_descriptor = os.open(
            root,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
        )
        temporary_name: str | None = None
        try:
            parts = PurePosixPath(normalized_path).parts
            for part in parts[:-1]:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=directory_descriptor)
                except FileExistsError:
                    pass
                child_descriptor = os.open(
                    part,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=directory_descriptor,
                )
                os.close(directory_descriptor)
                directory_descriptor = child_descriptor

            temporary_name = f".devforge-{uuid4().hex}.tmp"
            file_descriptor = os.open(
                temporary_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory_descriptor,
            )
            try:
                view = memoryview(content)
                while view:
                    written = os.write(file_descriptor, view)
                    view = view[written:]
                os.fsync(file_descriptor)
            finally:
                os.close(file_descriptor)

            os.replace(
                temporary_name,
                parts[-1],
                src_dir_fd=directory_descriptor,
                dst_dir_fd=directory_descriptor,
            )
            temporary_name = None
            os.fsync(directory_descriptor)
        finally:
            if temporary_name is not None:
                os.unlink(temporary_name, dir_fd=directory_descriptor)
            os.close(directory_descriptor)

    def list_tasks(self, workspace_id: UUID | None = None) -> list[Task]:
        sql = "SELECT * FROM tasks"
        params: tuple[str, ...] = ()
        if workspace_id is not None:
            sql += " WHERE workspace_id = ?"
            params = (str(workspace_id),)
        sql += " ORDER BY created_at DESC"
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [self._task(row) for row in rows]

    def get_task(self, task_id: UUID) -> Task | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM tasks WHERE id = ?", (str(task_id),)).fetchone()
            if row is None:
                return None
            events = connection.execute(
                "SELECT id, kind, message, metadata_json, created_at FROM task_events "
                "WHERE task_id = ? ORDER BY id",
                (str(task_id),),
            ).fetchall()
        task = self._task(row)
        task.events = [
            TaskEvent(
                id=event["id"],
                kind=event["kind"],
                message=event["message"],
                metadata=json.loads(event["metadata_json"]),
                created_at=event["created_at"],
            )
            for event in events
        ]
        return task

    def cancel_task(self, task_id: UUID, reason: str) -> Task | None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT status FROM tasks WHERE id = ?", (str(task_id),)
            ).fetchone()
            if row is None:
                return None
            current = TaskStatus(row["status"])
            if current is TaskStatus.BLOCKED or current is TaskStatus.QUEUED:
                self._apply_transition(
                    connection,
                    task_id,
                    current,
                    TaskStatus.CANCELLED,
                    "Task cancelled before execution",
                    {},
                )
                connection.execute(
                    "DELETE FROM task_leases WHERE task_id = ?", (str(task_id),)
                )
            elif current in {
                TaskStatus.STARTING,
                TaskStatus.RUNNING,
                TaskStatus.VERIFYING,
            }:
                connection.execute(
                    """
                    UPDATE tasks SET cancel_requested_at = ?, cancel_reason = ?,
                        updated_at = ? WHERE id = ?
                    """,
                    (_now(), "Operator requested cancellation", _now(), str(task_id)),
                )
                self._event(
                    connection,
                    task_id,
                    "cancel_requested",
                    "Cancellation requested; waiting for runtime shutdown",
                    {"status": current.value},
                )
                self._audit(connection, task_id, "cancel_requested", "recorded", _now())
            else:
                raise ValueError("Task cannot be cancelled in its current state")
        return self.get_task(task_id)

    def task_cancel_requested(self, task_id: UUID) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT cancel_requested_at FROM tasks WHERE id = ?",
                (str(task_id),),
            ).fetchone()
        if row is None:
            raise LookupError("Task not found")
        return row["cancel_requested_at"] is not None

    def transition_task(
        self,
        task_id: UUID,
        target: TaskStatus,
        *,
        runtime_confirmed_stopped: bool = False,
        worker_id: str | None = None,
    ) -> Task | None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT status FROM tasks WHERE id = ?", (str(task_id),)
            ).fetchone()
            if row is None:
                return None
            if worker_id is not None and connection.execute(
                """
                SELECT 1 FROM task_leases
                WHERE task_id = ? AND worker_id = ? AND lease_expires_at > ?
                """,
                (str(task_id), worker_id, _now()),
            ).fetchone() is None:
                raise PermissionError("Worker no longer owns the task lease")
            current = TaskStatus(row["status"])
            if target not in TASK_TRANSITIONS[current]:
                raise ValueError(
                    f"Task cannot transition from '{current.value}' to '{target.value}'"
                )
            if target is TaskStatus.COMPLETED:
                raise ValueError(
                    "Task completion requires an independent verification record; "
                    "completion is unavailable"
                )
            if (
                target is TaskStatus.CANCELLED
                and current is not TaskStatus.BLOCKED
                and not runtime_confirmed_stopped
            ):
                raise ValueError("Runtime shutdown must be confirmed before cancellation")
            message = (
                "Task timed out"
                if target is TaskStatus.TIMED_OUT
                else "Task failed; see local worker diagnostics"
                if target is TaskStatus.FAILED
                else f"Task state changed from {current.value} to {target.value}"
            )
            self._apply_transition(
                connection, task_id, current, target, message, {"from": current.value}
            )
        return self.get_task(task_id)

    def _apply_transition(
        self,
        connection: sqlite3.Connection,
        task_id: UUID,
        current: TaskStatus,
        target: TaskStatus,
        message: str,
        metadata: dict[str, str],
    ) -> None:
        now = _now()
        connection.execute(
            "UPDATE tasks SET status = ?, error = ?, updated_at = ? WHERE id = ?",
            (
                target.value,
                message if target in {TaskStatus.FAILED, TaskStatus.TIMED_OUT} else None,
                now,
                str(task_id),
            ),
        )
        self._event(
            connection,
            task_id,
            f"task_{target.value}",
            message,
            {"from": current.value, **metadata},
        )
        self._audit(connection, task_id, f"task_{target.value}", "recorded", now)

    def create_approval(self, task_id: UUID, action: ApprovalAction) -> Approval:
        now = _now()
        with self._connect() as connection:
            task = connection.execute(
                "SELECT status FROM tasks WHERE id = ?", (str(task_id),)
            ).fetchone()
            if task is None:
                raise LookupError("Task not found")
            if TaskStatus(task["status"]) is not TaskStatus.REVIEW:
                raise ValueError("Approval requests are only available during task review")
            cursor = connection.execute(
                "INSERT INTO approvals(task_id, action, status, created_at) "
                "VALUES (?, ?, ?, ?)",
                (str(task_id), action.value, ApprovalStatus.PENDING.value, now),
            )
            approval_id = cursor.lastrowid
            self._event(
                connection,
                task_id,
                "approval_requested",
                "Review record created; no action was executed",
                {"action": action.value, "status": ApprovalStatus.PENDING.value},
            )
            self._audit(
                connection,
                task_id,
                "approval_requested",
                "recorded",
                now,
                actor="authenticated-local-operator",
            )
        approval = self.get_approval(approval_id)
        if approval is None:
            raise RuntimeError("Persisted approval could not be loaded")
        return approval

    def list_approvals(self, status_filter: ApprovalStatus | None = None) -> list[Approval]:
        sql = "SELECT * FROM approvals"
        params: tuple[str, ...] = ()
        if status_filter is not None:
            sql += " WHERE status = ?"
            params = (status_filter.value,)
        sql += " ORDER BY created_at DESC, id DESC"
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [self._approval(row) for row in rows]

    def get_approval(self, approval_id: int) -> Approval | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
        return None if row is None else self._approval(row)

    def decide_approval(
        self,
        approval_id: int,
        decision: ApprovalStatus,
        actor: str = "authenticated-local-operator",
    ) -> Approval | None:
        if decision not in {ApprovalStatus.APPROVED, ApprovalStatus.REJECTED}:
            raise ValueError("A decision must be approved or rejected")
        now = _now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT a.task_id, a.status, t.status AS task_status
                FROM approvals a JOIN tasks t ON t.id = a.task_id
                WHERE a.id = ?
                """,
                (approval_id,),
            ).fetchone()
            if row is None:
                return None
            if TaskStatus(row["task_status"]) is not TaskStatus.REVIEW:
                raise ValueError("Approval decisions are only available during task review")
            if ApprovalStatus(row["status"]) is not ApprovalStatus.PENDING:
                raise ValueError("Approval has already been decided")
            task_id = UUID(row["task_id"])
            connection.execute(
                "UPDATE approvals SET status = ?, decided_at = ?, decided_by = ? "
                "WHERE id = ? AND status = ?",
                (decision.value, now, actor, approval_id, ApprovalStatus.PENDING.value),
            )
            self._event(
                connection,
                task_id,
                f"approval_{decision.value}",
                f"Approval was {decision.value}; no action was executed",
                {"status": decision.value},
            )
            self._audit(
                connection,
                task_id,
                f"approval_{decision.value}",
                "recorded",
                now,
                actor=actor,
            )
        return self.get_approval(approval_id)

    def register_artifact(
        self, task_id: UUID, relative_path: str, media_type: str
    ) -> Artifact:
        normalized_path = self._validate_relative_path(relative_path)
        if media_type not in ARTIFACT_MEDIA_TYPES:
            raise ValueError("Artifact media type is not available for safe preview")
        with self._connect() as connection:
            task = connection.execute(
                "SELECT workspace_id, status FROM tasks WHERE id = ?", (str(task_id),)
            ).fetchone()
            if task is None:
                raise LookupError("Task not found")
            if TaskStatus(task["status"]) is not TaskStatus.REVIEW:
                raise ValueError("Artifacts can only be collected for tasks under review")
            workspace_id = UUID(task["workspace_id"])

        file_descriptor = self._open_workspace_file(workspace_id, normalized_path)
        try:
            file_info = os.fstat(file_descriptor)
            if not stat.S_ISREG(file_info.st_mode):
                raise ValueError("Artifact must be a regular file")
            if file_info.st_size > ARTIFACT_MAX_BYTES:
                raise ValueError("Artifact exceeds the safe preview size limit")
            digest = hashlib.sha256()
            content = bytearray()
            size = 0
            while chunk := os.read(file_descriptor, 64 * 1024):
                size += len(chunk)
                if size > ARTIFACT_MAX_BYTES:
                    raise ValueError("Artifact exceeds the safe preview size limit")
                digest.update(chunk)
                content.extend(chunk)
            try:
                content.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ValueError("Artifact is not valid UTF-8 text") from error
        finally:
            os.close(file_descriptor)

        artifact_id = uuid4()
        created_at = _now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO artifacts(
                    id, task_id, workspace_id, relative_path, media_type,
                    size_bytes, sha256, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(artifact_id),
                    str(task_id),
                    str(workspace_id),
                    normalized_path,
                    media_type,
                    size,
                    digest.hexdigest(),
                    created_at,
                ),
            )
            self._event(
                connection,
                task_id,
                "artifact_recorded",
                "Text artifact metadata was recorded for review",
                {"media_type": media_type, "size_bytes": str(size)},
            )
            self._audit(connection, task_id, "artifact_recorded", "recorded", created_at)
            row = connection.execute(
                "SELECT * FROM artifacts WHERE id = ?", (str(artifact_id),)
            ).fetchone()
        if row is None:
            raise RuntimeError("Persisted artifact could not be loaded")
        return self._artifact(row)

    def list_artifacts(self, task_id: UUID) -> list[Artifact]:
        with self._connect() as connection:
            task = connection.execute(
                "SELECT id FROM tasks WHERE id = ?", (str(task_id),)
            ).fetchone()
            if task is None:
                raise LookupError("Task not found")
            rows = connection.execute(
                "SELECT * FROM artifacts WHERE task_id = ? ORDER BY created_at, id",
                (str(task_id),),
            ).fetchall()
        return [self._artifact(row) for row in rows]

    def list_audit_events(self, task_id: UUID) -> list[AuditEvent]:
        with self._connect() as connection:
            task = connection.execute(
                "SELECT id FROM tasks WHERE id = ?", (str(task_id),)
            ).fetchone()
            if task is None:
                raise LookupError("Task not found")
            rows = connection.execute(
                "SELECT id, task_id, operation, actor, result, created_at "
                "FROM audit_events WHERE task_id = ? ORDER BY id",
                (str(task_id),),
            ).fetchall()
        return [
            AuditEvent(
                id=row["id"],
                task_id=UUID(row["task_id"]),
                operation=row["operation"],
                actor=row["actor"],
                result=row["result"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def preview_artifact(self, artifact_id: UUID) -> ArtifactPreview | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM artifacts WHERE id = ?", (str(artifact_id),)
            ).fetchone()
        if row is None:
            return None

        artifact = self._artifact(row)
        file_descriptor = self._open_workspace_file(
            artifact.workspace_id, artifact.relative_path
        )
        try:
            file_info = os.fstat(file_descriptor)
            if not stat.S_ISREG(file_info.st_mode) or file_info.st_size > ARTIFACT_MAX_BYTES:
                raise ValueError("Artifact is not available for safe preview")
            content_bytes = bytearray()
            digest = hashlib.sha256()
            while chunk := os.read(file_descriptor, 64 * 1024):
                content_bytes.extend(chunk)
                digest.update(chunk)
                if len(content_bytes) > ARTIFACT_MAX_BYTES:
                    raise ValueError("Artifact exceeds the safe preview size limit")
        finally:
            os.close(file_descriptor)

        if (
            len(content_bytes) != artifact.size_bytes
            or digest.hexdigest() != artifact.sha256
        ):
            raise ValueError("Artifact changed after it was recorded")
        try:
            content = content_bytes.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("Artifact is not valid UTF-8 text") from error
        return ArtifactPreview(**artifact.model_dump(), content=content)

    @staticmethod
    def _validate_relative_path(value: str) -> str:
        if not value or "\\" in value or "\x00" in value:
            raise ValueError("Artifact path must be a normalized relative path")
        path = PurePosixPath(value)
        if (
            path.is_absolute()
            or not path.parts
            or any(part in {"", ".", ".."} for part in path.parts)
            or path.as_posix() != value
        ):
            raise ValueError("Artifact path must be a normalized relative path")
        return value

    def _open_workspace_file(self, workspace_id: UUID, relative_path: str) -> int:
        self._validate_relative_path(relative_path)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT path FROM workspaces WHERE id = ?", (str(workspace_id),)
            ).fetchone()
        if row is None:
            raise LookupError("Workspace not found")

        expected = self.workspaces_dir / str(workspace_id)
        if (
            self.workspaces_dir.is_symlink()
            or self.workspaces_dir.resolve().parent != self.data_dir
            or row["path"] != str(expected)
            or expected.is_symlink()
        ):
            raise PermissionError("Workspace path is outside managed storage")

        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        current_fd = os.open(expected, directory_flags)
        try:
            parts = PurePosixPath(relative_path).parts
            for part in parts[:-1]:
                next_fd = os.open(part, directory_flags, dir_fd=current_fd)
                os.close(current_fd)
                current_fd = next_fd
            file_fd = os.open(
                parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current_fd
            )
            if not stat.S_ISREG(os.fstat(file_fd).st_mode):
                os.close(file_fd)
                raise ValueError("Artifact must be a regular file")
            return file_fd
        finally:
            os.close(current_fd)

    @staticmethod
    def _event(
        connection: sqlite3.Connection,
        task_id: UUID,
        kind: str,
        message: str,
        metadata: dict[str, str],
    ) -> None:
        connection.execute(
            "INSERT INTO task_events(task_id, kind, message, metadata_json, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (str(task_id), kind, message, json.dumps(metadata, sort_keys=True), _now()),
        )

    @staticmethod
    def _audit(
        connection: sqlite3.Connection,
        task_id: UUID,
        operation: str,
        result: str,
        created_at: str,
        actor: str = "local-user",
    ) -> None:
        connection.execute(
            "INSERT INTO audit_events(task_id, operation, actor, result, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (str(task_id), operation, actor, result, created_at),
        )

    @staticmethod
    def _approval(row: sqlite3.Row) -> Approval:
        return Approval(
            id=row["id"],
            task_id=UUID(row["task_id"]),
            action=ApprovalAction(row["action"]),
            status=ApprovalStatus(row["status"]),
            created_at=row["created_at"],
            decided_at=row["decided_at"],
            decided_by=row["decided_by"],
        )

    @staticmethod
    def _artifact(row: sqlite3.Row) -> Artifact:
        return Artifact(
            id=UUID(row["id"]),
            task_id=UUID(row["task_id"]),
            workspace_id=UUID(row["workspace_id"]),
            relative_path=row["relative_path"],
            media_type=row["media_type"],
            size_bytes=row["size_bytes"],
            sha256=row["sha256"],
            created_at=row["created_at"],
        )

    @staticmethod
    def _task(row: sqlite3.Row) -> Task:
        return Task(
            id=UUID(row["id"]),
            workspace_id=UUID(row["workspace_id"]),
            prompt=row["prompt"],
            status=TaskStatus(row["status"]),
            outcome=row["outcome"],
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
