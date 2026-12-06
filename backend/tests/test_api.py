from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from devforge_api.config import Settings
from devforge_api.main import create_app
from devforge_api.models import (
    AgentAvailability,
    Task,
    TaskStatus,
)
from devforge_api.store import Store


def test_health_reports_openhands_worker_unavailable(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["agent"]["available"] is False
    assert response.json()["agent"]["provider"] == "OpenHands"
    assert (
        "worker is not reporting a fresh healthy heartbeat"
        in response.json()["agent"]["reason"]
    )
    assert response.json()["browser_use"] == "deferred"


def test_authentication_protects_api_and_logout_revokes_session(
    client: TestClient,
) -> None:
    client.post("/api/v1/auth/logout")
    assert client.get("/api/v1/workspaces").status_code == 401
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/auth/session").json() == {"authenticated": False}

    login = client.post(
        "/api/v1/auth/login",
        json={"password": "test-only-secret-" + "x" * 32},
    )
    assert login.status_code == 200
    assert login.json() == {"authenticated": True}
    cookie = login.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "path=/api/v1" in cookie
    assert client.get("/api/v1/workspaces").status_code == 200

    logout = client.post("/api/v1/auth/logout")
    assert logout.status_code == 200
    assert client.get("/api/v1/workspaces").status_code == 401


def test_login_rejects_bad_password_and_limits_repeated_failures(
    client: TestClient,
) -> None:
    for _ in range(4):
        response = client.post("/api/v1/auth/login", json={"password": "wrong"})
        assert response.status_code == 401
    lockout = client.post("/api/v1/auth/login", json={"password": "wrong"})
    assert lockout.status_code == 429
    limited = client.post(
        "/api/v1/auth/login",
        json={"password": "test-only-secret-" + "x" * 32},
    )
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "900"


def test_unsafe_api_requests_require_an_allowed_origin(client: TestClient) -> None:
    response = client.post(
        "/api/v1/workspaces",
        json={"name": "Blocked origin"},
        headers={"Origin": "https://attacker.example"},
    )
    assert response.status_code == 403
    assert "not allowed" in response.json()["detail"]


def test_expired_session_is_rejected_and_deleted(client: TestClient) -> None:
    token = client.cookies.get("devforge_session")
    assert token
    digest = sha256(token.encode("ascii")).hexdigest()
    with client.app.state.store._connect() as connection:
        connection.execute(
            "UPDATE auth_sessions SET expires_at = '2000-01-01T00:00:00+00:00' "
            "WHERE token_hash = ?",
            (digest,),
        )
    assert client.get("/api/v1/workspaces").status_code == 401
    with client.app.state.store._connect() as connection:
        assert connection.execute(
            "SELECT 1 FROM auth_sessions WHERE token_hash = ?", (digest,)
        ).fetchone() is None


def test_auth_startup_fails_without_a_strong_configured_password() -> None:
    with TemporaryDirectory(prefix="devforge-auth-config-") as directory:
        data_dir = Path(directory) / "data"
        settings = Settings(
            data_dir=data_dir,
            cors_origins=("http://localhost:5173",),
            auth_password="too-short",
        )
        with pytest.raises(RuntimeError, match="at least 32 characters"):
            with TestClient(create_app(settings=settings)):
                pass


def test_task_submission_requires_a_live_worker(client: TestClient) -> None:
    workspace_response = client.post("/api/v1/workspaces", json={"name": "Demo project"})
    assert workspace_response.status_code == 201
    workspace = workspace_response.json()
    workspace_path = Path(client.app.state.store.workspaces_dir / workspace["id"])
    assert workspace_path.is_dir()
    assert workspace_path.parent == client.app.state.store.workspaces_dir

    response = client.post(
        "/api/v1/tasks",
        json={"workspace_id": workspace["id"], "prompt": "Make a safe code change"},
    )
    assert response.status_code == 503
    assert "worker" in response.json()["detail"].lower()
    assert not list(workspace_path.iterdir())
    assert client.get("/api/v1/tasks").json() == []


def test_task_submission_is_persisted_in_queue_when_worker_is_healthy(
    client: TestClient,
) -> None:
    workspace = client.post(
        "/api/v1/workspaces", json={"name": "Worker queue integration"}
    ).json()
    client.app.state.store.heartbeat_worker("test-worker", status="ready")

    response = client.post(
        "/api/v1/tasks",
        json={"workspace_id": workspace["id"], "prompt": "Create a harmless file"},
    )

    assert response.status_code == 201
    task = response.json()
    assert task["status"] == "queued"
    assert task["events"][0]["kind"] == "task_queued"
    assert client.get(f"/api/v1/tasks/{task['id']}").json()["status"] == "queued"


def test_store_queues_and_atomically_claims_tasks_in_order() -> None:
    with TemporaryDirectory(prefix="devforge-queue-test-") as directory:
        root = Path(directory)
        store = Store(root / "data", root / "data/devforge.sqlite3", root / "data/workspaces")
        store.initialize()
        workspace = store.create_workspace("Worker queue")
        first = store.create_queued_task(workspace.id, "First task")
        second = store.create_queued_task(workspace.id, "Second task")

        claimed_first = store.claim_next_queued_task()
        claimed_second = store.claim_next_queued_task()

        assert claimed_first is not None
        assert claimed_first.id == first.id
        assert claimed_first.status is TaskStatus.STARTING
        assert claimed_second is not None
        assert claimed_second.id == second.id
        assert claimed_second.status is TaskStatus.STARTING
        assert store.claim_next_queued_task() is None
        assert [event.kind for event in claimed_first.events] == [
            "task_queued",
            "task_starting",
        ]


def test_worker_lease_prevents_duplicate_execution_and_expires() -> None:
    with TemporaryDirectory(prefix="devforge-worker-lease-") as directory:
        root = Path(directory)
        store = Store(root / "data", root / "data/devforge.sqlite3", root / "data/workspaces")
        store.initialize()
        workspace = store.create_workspace("Lease test")
        task = store.create_queued_task(workspace.id, "Lease task")

        assert store.acquire_task_lease(task.id, "worker-a", ttl_seconds=30)
        assert not store.acquire_task_lease(task.id, "worker-b", ttl_seconds=30)
        assert store.heartbeat_task_lease(task.id, "worker-a", ttl_seconds=30)
        assert store.release_task_lease(task.id, "worker-a")
        assert not store.heartbeat_task_lease(task.id, "worker-a", ttl_seconds=30)

        expired = store.acquire_task_lease(
            task.id,
            "worker-c",
            ttl_seconds=1,
            now="2000-01-01T00:00:00+00:00",
        )
        assert expired is True
        assert store.heartbeat_task_lease(
            task.id,
            "worker-c",
            ttl_seconds=1,
            now="2000-01-01T00:00:00+00:00",
        ) is False


def test_reconcile_stale_task_leases_releases_expired_workers() -> None:
    with TemporaryDirectory(prefix="devforge-worker-reconcile-") as directory:
        root = Path(directory)
        store = Store(root / "data", root / "data/devforge.sqlite3", root / "data/workspaces")
        store.initialize()
        workspace = store.create_workspace("Lease recovery")
        task = store.create_queued_task(workspace.id, "Recover expired lease")

        assert store.acquire_task_lease(
            task.id,
            "worker-a",
            ttl_seconds=1,
            now="2000-01-01T00:00:00+00:00",
        )
        container_id = "a" * 64
        store.record_task_event(
            task.id,
            "agent_server_started",
            "Agent Server started",
            {"container_id": container_id},
        )
        store.initialize()
        assert store.expired_task_agent_server_ids(
            now="2000-01-01T00:00:02+00:00"
        ) == [container_id]
        assert store.reconcile_stale_task_leases(now="2000-01-01T00:00:02+00:00") == 1
        assert store.expired_task_agent_server_ids(
            now="2000-01-01T00:00:02+00:00"
        ) == []
        assert store.acquire_task_lease(
            task.id,
            "worker-b",
            ttl_seconds=30,
            now="2000-01-01T00:00:02+00:00",
        )


def test_worker_workspace_resolution_rejects_symlinked_workspace() -> None:
    with TemporaryDirectory(prefix="devforge-workspace-path-test-") as directory:
        root = Path(directory)
        store = Store(root / "data", root / "data/devforge.sqlite3", root / "data/workspaces")
        store.initialize()
        workspace = store.create_workspace("Symlink test")
        external = root / "external"
        external.mkdir()
        workspace_path = store.workspaces_dir / str(workspace.id)
        workspace_path.rmdir()
        workspace_path.symlink_to(external, target_is_directory=True)

        with pytest.raises(PermissionError, match="outside managed storage"):
            store.get_workspace_directory(workspace.id)
        assert list(external.iterdir()) == []


def test_workspace_file_transfer_is_bounded_and_rejects_symlinks() -> None:
    with TemporaryDirectory(prefix="devforge-workspace-transfer-test-") as directory:
        root = Path(directory)
        store = Store(root / "data", root / "data/devforge.sqlite3", root / "data/workspaces")
        store.initialize()
        workspace = store.create_workspace("File transfer")

        store.write_workspace_file(workspace.id, "src/add.py", b"def add(a, b): return a + b")
        assert store.list_workspace_files(workspace.id) == {
            "src/add.py": len(b"def add(a, b): return a + b")
        }
        assert (
            store.read_workspace_file(workspace.id, "src/add.py")
            == b"def add(a, b): return a + b"
        )
        with pytest.raises(ValueError, match="normalized relative path"):
            store.write_workspace_file(workspace.id, "../outside.py", b"unsafe")

        (store.workspaces_dir / str(workspace.id) / "link.py").symlink_to(
            root / "outside.py"
        )
        with pytest.raises(PermissionError, match="symbolic link"):
            store.list_workspace_files(workspace.id)


def test_workspace_name_rejects_path_syntax(client: TestClient) -> None:
    response = client.post("/api/v1/workspaces", json={"name": "../outside"})
    assert response.status_code == 422


def test_task_requires_existing_workspace(client: TestClient) -> None:
    response = client.post(
        "/api/v1/tasks",
        json={"workspace_id": "00000000-0000-0000-0000-000000000001", "prompt": "test"},
    )
    assert response.status_code == 404


def test_task_rejects_whitespace_prompt(client: TestClient) -> None:
    workspace = client.post("/api/v1/workspaces", json={"name": "Prompt validation"}).json()
    response = client.post(
        "/api/v1/tasks",
        json={"workspace_id": workspace["id"], "prompt": "   "},
    )
    assert response.status_code == 422


def test_task_lists_are_scoped_to_the_requested_workspace(client: TestClient) -> None:
    first = client.post("/api/v1/workspaces", json={"name": "First"}).json()
    second = client.post("/api/v1/workspaces", json={"name": "Second"}).json()
    first_task = client.app.state.store.create_blocked_task(
        UUID(first["id"]), "First task", "Test-only blocked task"
    )
    client.app.state.store.create_blocked_task(
        UUID(second["id"]), "Second task", "Test-only blocked task"
    )

    response = client.get("/api/v1/tasks", params={"workspace_id": first["id"]})
    assert response.status_code == 200
    assert [task["id"] for task in response.json()] == [str(first_task.id)]


def test_workspace_storage_rejects_symlinked_directory() -> None:
    with TemporaryDirectory(prefix="devforge-storage-test-") as directory:
        root = Path(directory)
        outside = root / "outside"
        outside.mkdir()
        data_dir = root / "data"
        data_dir.mkdir()
        workspaces_dir = data_dir / "workspaces"
        workspaces_dir.symlink_to(outside, target_is_directory=True)
        store = Store(data_dir, data_dir / "devforge.sqlite3", workspaces_dir)

        with pytest.raises(RuntimeError, match="Workspace storage"):
            store.initialize()
        assert list(outside.iterdir()) == []


def test_injected_available_runtime_cannot_claim_unimplemented_execution() -> None:
    class AvailableRuntime:
        def availability(self) -> AgentAvailability:
            return AgentAvailability(
                available=True,
                provider="test-double",
                model="test-model",
            )

    with TemporaryDirectory(prefix="devforge-injected-runtime-") as directory:
        data_dir = Path(directory) / "data"
        settings = Settings(
            data_dir=data_dir,
            cors_origins=("http://localhost:5173",),
            auth_password="test-only-secret-" + "x" * 32,
        )
        with TestClient(
            create_app(settings, AvailableRuntime()),
            headers={"Origin": "http://localhost:5173"},
        ) as client:
            client.post(
                "/api/v1/auth/login",
                json={"password": settings.auth_password},
            )
            workspace = client.post(
                "/api/v1/workspaces", json={"name": "Injected runtime"}
            ).json()
            response = client.post(
                "/api/v1/tasks",
                json={"workspace_id": workspace["id"], "prompt": "Must not run"},
            )

            assert response.status_code == 503
            assert "worker" in response.json()["detail"].lower()
            assert client.get("/api/v1/tasks").json() == []


def test_cancel_blocked_task_is_audited(client: TestClient) -> None:
    task = _create_blocked_task(client)

    response = client.post(
        f"/api/v1/tasks/{task['id']}/cancel",
        json={"reason": "No longer needed"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["events"][-1]["kind"] == "task_cancelled"


def test_completed_task_cannot_be_cancelled(client: TestClient) -> None:
    task = _create_blocked_task(client)
    with client.app.state.store._connect() as connection:
        connection.execute(
            "UPDATE tasks SET status = 'completed' WHERE id = ?", (task["id"],)
        )

    response = client.post(f"/api/v1/tasks/{task['id']}/cancel", json={})
    assert response.status_code == 409


def _create_blocked_task(client: TestClient) -> dict:
    workspace = client.post(
        "/api/v1/workspaces", json={"name": "Lifecycle test"}
    ).json()
    task = client.app.state.store.create_blocked_task(
        UUID(workspace["id"]),
        "Never execute in this test",
        "Test-only blocked task",
    )
    return task.model_dump(mode="json")


def test_task_lifecycle_allows_only_declared_transitions(client: TestClient) -> None:
    store = client.app.state.store
    task = _create_blocked_task(client)
    task_id = task["id"]
    with store._connect() as connection:
        connection.execute("UPDATE tasks SET status = 'queued' WHERE id = ?", (task_id,))

    started = store.transition_task(task_id, TaskStatus.STARTING)
    assert started is not None and started.status is TaskStatus.STARTING
    running = store.transition_task(task_id, TaskStatus.RUNNING)
    assert running is not None and running.status is TaskStatus.RUNNING
    with pytest.raises(ValueError, match="cannot transition"):
        store.transition_task(task_id, TaskStatus.QUEUED)

    failed = store.transition_task(task_id, TaskStatus.FAILED)
    assert failed is not None and failed.status is TaskStatus.FAILED
    assert failed.error == "Task failed; see local worker diagnostics"
    with pytest.raises(ValueError, match="cannot transition"):
        store.transition_task(task_id, TaskStatus.RUNNING)


def test_task_cannot_complete_without_independent_verification(client: TestClient) -> None:
    store = client.app.state.store
    task = _create_blocked_task(client)
    with store._connect() as connection:
        connection.execute(
            "UPDATE tasks SET status = 'review' WHERE id = ?", (task["id"],)
        )

    with pytest.raises(ValueError, match="independent verification"):
        store.transition_task(task["id"], TaskStatus.COMPLETED)
    assert store.get_task(task["id"]).status is TaskStatus.REVIEW


def test_task_timeout_is_terminal_and_recorded(client: TestClient) -> None:
    store = client.app.state.store
    task = _create_blocked_task(client)
    with store._connect() as connection:
        connection.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (task["id"],))

    timed_out = store.transition_task(task["id"], TaskStatus.TIMED_OUT)
    assert timed_out is not None
    assert timed_out.status is TaskStatus.TIMED_OUT
    assert timed_out.error == "Task timed out"
    assert timed_out.events[-1].kind == "task_timed_out"
    assert timed_out.events[-1].metadata == {"from": "running"}

    with pytest.raises(ValueError, match="cannot transition"):
        store.transition_task(task["id"], TaskStatus.RUNNING)


def test_active_task_cancellation_requires_runtime_shutdown_confirmation(
    client: TestClient,
) -> None:
    task = _create_blocked_task(client)
    with client.app.state.store._connect() as connection:
        connection.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (task["id"],))

    response = client.post(f"/api/v1/tasks/{task['id']}/cancel", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "running"
    assert response.json()["events"][-1]["kind"] == "cancel_requested"
    assert client.app.state.store.get_task(task["id"]).status is TaskStatus.RUNNING


def test_approval_decisions_are_persisted_audited_and_never_execute_actions(
    client: TestClient,
) -> None:
    store = client.app.state.store
    task = _create_blocked_task(client)
    with store._connect() as connection:
        connection.execute(
            "UPDATE tasks SET status = 'review' WHERE id = ?", (task["id"],)
        )

    created = client.post(
        f"/api/v1/tasks/{task['id']}/approvals", json={"action": "file_write"}
    )
    assert created.status_code == 201
    approval = created.json()
    assert approval["status"] == "pending"

    decided = client.post(
        f"/api/v1/approvals/{approval['id']}/decision",
        json={"decision": "approved"},
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == "approved"
    assert decided.json()["decided_by"] == "local-user"
    assert store.get_task(task["id"]).status is TaskStatus.REVIEW
    assert store.get_task(task["id"]).events[-1].kind == "approval_approved"
    audit_response = client.get(f"/api/v1/tasks/{task['id']}/audit")
    assert audit_response.status_code == 200
    assert [event["operation"] for event in audit_response.json()] == [
        "approval_requested",
        "approval_approved",
    ]
    with store._connect() as connection:
        audit = connection.execute(
            "SELECT operation, actor, result FROM audit_events WHERE task_id = ? "
            "ORDER BY id",
            (task["id"],),
        ).fetchall()
    assert [row["operation"] for row in audit] == [
        "approval_requested",
        "approval_approved",
    ]
    assert {row["actor"] for row in audit} == {"local-user"}
    assert {row["result"] for row in audit} == {"recorded"}


def test_approval_requires_review_state_and_decisions_are_final(client: TestClient) -> None:
    task = _create_blocked_task(client)
    response = client.post(
        f"/api/v1/tasks/{task['id']}/approvals", json={"action": "file_write"}
    )
    assert response.status_code == 409
    assert client.get("/api/v1/approvals").json() == []

    with client.app.state.store._connect() as connection:
        connection.execute("UPDATE tasks SET status = 'review' WHERE id = ?", (task["id"],))
    approval = client.post(
        f"/api/v1/tasks/{task['id']}/approvals", json={"action": "file_write"}
    ).json()
    rejected = client.post(
        f"/api/v1/approvals/{approval['id']}/decision", json={"decision": "rejected"}
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    repeated = client.post(
        f"/api/v1/approvals/{approval['id']}/decision", json={"decision": "approved"}
    )
    assert repeated.status_code == 409
    pending = client.post(
        f"/api/v1/approvals/{approval['id']}/decision", json={"decision": "pending"}
    )
    assert pending.status_code == 422


def test_approval_decision_requires_task_to_remain_under_review(client: TestClient) -> None:
    task = _create_blocked_task(client)
    _move_task_to_review(client, task["id"])
    approval = client.post(
        f"/api/v1/tasks/{task['id']}/approvals", json={"action": "file_write"}
    ).json()
    with client.app.state.store._connect() as connection:
        connection.execute("UPDATE tasks SET status = 'failed' WHERE id = ?", (task["id"],))
    response = client.post(
        f"/api/v1/approvals/{approval['id']}/decision", json={"decision": "approved"}
    )
    assert response.status_code == 409
    assert client.app.state.store.get_approval(approval["id"]).status.value == "pending"


def test_schema_migrations_are_versioned_and_idempotent(client: TestClient) -> None:
    store = client.app.state.store
    store.initialize()
    with store._connect() as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert version == 9
    assert {"approvals", "audit_events", "artifacts"} <= tables
    assert "auth_sessions" in tables
    assert "worker_heartbeats" in tables
    assert "artifact_promotion_journal" in tables
    assert "rate_limit_events" in tables
    assert "worker_fencing_tokens" in tables


def test_schema_v2_upgrade_adds_auth_sessions_without_losing_existing_tables(
    client: TestClient,
) -> None:
    store = client.app.state.store
    with store._connect() as connection:
        connection.execute("DROP TABLE auth_sessions")
        connection.execute("PRAGMA user_version = 2")

    store.initialize()
    with store._connect() as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert version == 9
    expected_tables = {
        "workspaces",
        "tasks",
        "approvals",
        "audit_events",
        "artifacts",
        "auth_sessions",
        "worker_heartbeats",
        "artifact_promotion_journal",
        "rate_limit_events",
        "worker_fencing_tokens",
    }
    assert expected_tables <= tables


def test_workspace_and_task_persist_across_store_reinitialization(
    client: TestClient,
) -> None:
    workspace = client.post(
        "/api/v1/workspaces", json={"name": "Persistence test"}
    ).json()
    task = client.post(
        "/api/v1/tasks",
        json={"workspace_id": workspace["id"], "prompt": "Persist blocked record"},
    )
    assert task.status_code == 503
    persisted_task = client.app.state.store.create_blocked_task(
        UUID(workspace["id"]),
        "Persist blocked record",
        "Test-only blocked task",
    )
    settings = client.app.state.store
    reopened = Store(
        settings.data_dir,
        settings.database_path,
        settings.workspaces_dir,
    )
    reopened.initialize()
    assert reopened.get_task(persisted_task.id).status is TaskStatus.BLOCKED
    assert reopened.get_workspace(workspace["id"]).name == "Persistence test"


def test_cancel_reason_is_not_written_to_task_or_audit_events(client: TestClient) -> None:
    task = _create_blocked_task(client)
    sentinel = "SECRET_SENTINEL_DO_NOT_LOG"
    response = client.post(
        f"/api/v1/tasks/{task['id']}/cancel", json={"reason": sentinel}
    )
    assert response.status_code == 200
    assert sentinel not in response.text
    with client.app.state.store._connect() as connection:
        rows = connection.execute(
            "SELECT message FROM task_events WHERE task_id = ?", (task["id"],)
        ).fetchall()
        audit = connection.execute(
            "SELECT operation, actor, result FROM audit_events WHERE task_id = ?",
            (task["id"],),
        ).fetchall()
    assert all(sentinel not in row["message"] for row in rows)
    assert sentinel not in repr([tuple(row) for row in audit])


def _move_task_to_review(client: TestClient, task_id: str) -> None:
    with client.app.state.store._connect() as connection:
        connection.execute("UPDATE tasks SET status = 'review' WHERE id = ?", (task_id,))


def test_artifact_listing_and_preview_are_scoped_and_digest_checked(
    client: TestClient,
) -> None:
    task = _create_blocked_task(client)
    _move_task_to_review(client, task["id"])
    workspace_path = (
        client.app.state.store.workspaces_dir / task["workspace_id"]
    )
    artifact_file = workspace_path / "result.txt"
    artifact_file.write_text("verified text\n", encoding="utf-8")
    artifact = client.app.state.store.register_artifact(
        task["id"], "result.txt", "text/plain"
    )

    listed = client.get(f"/api/v1/tasks/{task['id']}/artifacts")
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == str(artifact.id)
    assert "workspace_path" not in listed.json()[0]
    preview = client.get(f"/api/v1/artifacts/{artifact.id}/preview")
    assert preview.status_code == 200
    assert preview.json()["content"] == "verified text\n"

    artifact_file.write_text("changed after collection\n", encoding="utf-8")
    changed = client.get(f"/api/v1/artifacts/{artifact.id}/preview")
    assert changed.status_code == 409
    assert changed.json()["detail"] == "Artifact is not available"
    assert client.get(
        "/api/v1/tasks/00000000-0000-0000-0000-000000000001/artifacts"
    ).status_code == 404


def test_artifact_registration_rejects_traversal_and_symlinks(client: TestClient) -> None:
    task = _create_blocked_task(client)
    _move_task_to_review(client, task["id"])
    store = client.app.state.store
    workspace_path = store.workspaces_dir / task["workspace_id"]

    with pytest.raises(ValueError, match="normalized relative path"):
        store.register_artifact(task["id"], "../secret.txt", "text/plain")
    with pytest.raises(ValueError, match="normalized relative path"):
        store.register_artifact(task["id"], ".", "text/plain")
    with pytest.raises(ValueError, match="normalized relative path"):
        store.register_artifact(task["id"], "C:\\outside.txt", "text/plain")

    outside = workspace_path.parent / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    (workspace_path / "linked.txt").symlink_to(outside)
    with pytest.raises(OSError):
        store.register_artifact(task["id"], "linked.txt", "text/plain")


def test_artifacts_are_limited_to_safe_text_types_and_size(client: TestClient) -> None:
    task = _create_blocked_task(client)
    _move_task_to_review(client, task["id"])
    workspace_path = (
        client.app.state.store.workspaces_dir / task["workspace_id"]
    )
    (workspace_path / "page.html").write_text("<script>alert(1)</script>", encoding="utf-8")
    with pytest.raises(ValueError, match="media type"):
        client.app.state.store.register_artifact(
            task["id"], "page.html", "text/html"
        )

    (workspace_path / "large.txt").write_bytes(b"x" * 1_000_001)
    with pytest.raises(ValueError, match="size limit"):
        client.app.state.store.register_artifact(
            task["id"], "large.txt", "text/plain"
        )


def test_durable_rate_limit_rejects_concurrent_requests(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    data_dir = tmp_path / "data"
    store = Store(data_dir, data_dir / "devforge.sqlite3", data_dir / "workspaces")
    store.initialize()

    def consume() -> tuple[bool, int]:
        return store.consume_rate_limit(
            scope="task_submission",
            identity_key="session-token-digest",
            limit=3,
            window_seconds=60,
        )

    with ThreadPoolExecutor(max_workers=10) as executor:
        results = list(executor.map(lambda _: consume(), range(10)))

    assert sum(allowed for allowed, _ in results) == 3
    assert sum(not allowed for allowed, _ in results) == 7
    assert all(retry_after >= 1 for allowed, retry_after in results if not allowed)


def test_durable_rate_limit_survives_reopen_and_expires(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    store = Store(data_dir, data_dir / "devforge.sqlite3", data_dir / "workspaces")
    store.initialize()

    for _ in range(2):
        allowed, retry_after = store.consume_rate_limit(
            scope="task_submission",
            identity_key="restart-key",
            limit=2,
            window_seconds=60,
            now="2026-12-06T00:00:00+00:00",
        )
        assert allowed

    reopened = Store(data_dir, data_dir / "devforge.sqlite3", data_dir / "workspaces")
    reopened.initialize()
    allowed, retry_after = reopened.consume_rate_limit(
        scope="task_submission",
        identity_key="restart-key",
        limit=2,
        window_seconds=60,
        now="2026-12-06T00:00:30+00:00",
    )
    assert not allowed
    assert retry_after == 30

    allowed, retry_after = reopened.consume_rate_limit(
        scope="task_submission",
        identity_key="restart-key",
        limit=2,
        window_seconds=60,
        now="2026-12-06T00:01:01+00:00",
    )
    assert allowed
    assert retry_after == 0


def test_api_security_headers_and_correlation_id(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
    assert response.headers["X-Correlation-ID"]


def test_request_content_length_limit_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/v1/workspaces",
        content=b"x" * (1024 * 1024 + 1),
        headers={
            "Origin": "http://localhost:5173",
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 413
    assert response.json()["detail"] == "Request body too large"
    assert response.headers["X-Correlation-ID"]


def test_idempotent_task_submission_returns_existing_task(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    store = Store(data_dir, data_dir / "devforge.sqlite3", data_dir / "workspaces")
    store.initialize()
    workspace = store.create_workspace("Idempotency")

    first = store.create_queued_task(
        workspace.id,
        "Create one result",
        idempotency_key="submission-123",
    )
    second = store.create_queued_task(
        workspace.id,
        "Create one result",
        idempotency_key="submission-123",
    )

    assert first.id == second.id
    assert len(store.list_tasks(workspace.id)) == 1


def test_worker_fencing_tokens_reject_stale_worker(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    store = Store(data_dir, data_dir / "devforge.sqlite3", data_dir / "workspaces")
    store.initialize()

    first = store.issue_worker_fencing_token("worker-a")
    second = store.issue_worker_fencing_token("worker-a")
    store.issue_worker_fencing_token("worker-b")

    assert first == 1
    assert second == 2
    assert not store.assert_worker_fencing_token("worker-a", first)
    assert store.assert_worker_fencing_token("worker-a", second)


def test_transient_task_retry_is_bounded_and_persistent(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    store = Store(data_dir, data_dir / "devforge.sqlite3", data_dir / "workspaces")
    store.initialize()
    workspace = store.create_workspace("Retry")
    task = store.create_queued_task(workspace.id, "Transient task")

    assert store.claim_next_queued_task(worker_id="worker-a", lease_ttl_seconds=30)
    assert store.retry_task_after_worker_error(task.id, "worker-a", max_retries=2)
    retried = store.get_task(task.id)
    assert retried.status is TaskStatus.QUEUED

    assert store.claim_next_queued_task(worker_id="worker-b", lease_ttl_seconds=30)
    assert store.retry_task_after_worker_error(task.id, "worker-b", max_retries=2)

    assert store.claim_next_queued_task(worker_id="worker-c", lease_ttl_seconds=30)
    assert not store.retry_task_after_worker_error(task.id, "worker-c", max_retries=2)


def test_concurrent_idempotent_submissions_create_one_task(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    data_dir = tmp_path / "data"
    store = Store(data_dir, data_dir / "devforge.sqlite3", data_dir / "workspaces")
    store.initialize()
    workspace = store.create_workspace("Concurrent idempotency")

    def submit(_: int) -> UUID:
        task = store.create_queued_task(
            workspace.id,
            "Create exactly one result",
            idempotency_key="concurrent-key",
        )
        return task.id

    with ThreadPoolExecutor(max_workers=10) as executor:
        task_ids = list(executor.map(submit, range(10)))

    assert len(set(task_ids)) == 1
    assert len(store.list_tasks(workspace.id)) == 1


def test_two_workers_cannot_claim_the_same_task_concurrently(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    data_dir = tmp_path / "data"
    store = Store(data_dir, data_dir / "devforge.sqlite3", data_dir / "workspaces")
    store.initialize()
    workspace = store.create_workspace("Concurrent claim")
    store.create_queued_task(workspace.id, "One claimed task")

    def claim(worker_id: str) -> Task | None:
        return store.claim_next_queued_task(
            worker_id=worker_id,
            lease_ttl_seconds=30,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        claims = list(executor.map(claim, ("worker-a", "worker-b")))

    successes = [task for task in claims if task is not None]
    assert len(successes) == 1


def test_github_status_is_honest_when_cli_is_unavailable(client: TestClient) -> None:
    from unittest.mock import patch

    with patch("devforge_api.github.shutil.which", return_value=None):
        response = client.get("/api/v1/github/status")
    assert response.status_code == 200
    body = response.json()
    assert body["connected"] is False
    assert body["login"] is None
    assert body["reason"]


def test_github_status_never_exposes_a_token(client: TestClient) -> None:
    response = client.get("/api/v1/github/status")
    assert "token" not in response.json()
