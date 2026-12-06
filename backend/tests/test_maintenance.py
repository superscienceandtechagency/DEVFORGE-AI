from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from devforge_api.maintenance import (
    check_database,
    create_application_backup,
    create_backup,
    main,
    prune_backups,
    restore_application_backup,
    restore_database,
)
from devforge_api.models import Task, TaskStatus, Workspace
from devforge_api.store import Store


def _create_database(path: Path) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute(
            "CREATE TABLE child (parent_id INTEGER REFERENCES parent(id), value TEXT NOT NULL)"
        )
        connection.execute("INSERT INTO parent VALUES (1, 'kept')")
        connection.execute("INSERT INTO child VALUES (1, 'related')")


def _create_application_data(
    data_directory: Path,
) -> tuple[Store, Workspace, Task, bytes]:
    store = Store(
        data_directory,
        data_directory / "devforge.sqlite3",
        data_directory / "workspaces",
    )
    store.initialize()
    workspace = store.create_workspace("Backup acceptance")
    task = store.create_queued_task(workspace.id, "Preserve task and artifact")
    content = b"DEVFORGE-BACKUP-RESTORE-ACCEPTANCE"
    store.write_workspace_file(workspace.id, "nested/result.txt", content)
    with store._connect() as connection:
        connection.execute(
            "UPDATE tasks SET status = ? WHERE id = ?",
            (TaskStatus.REVIEW.value, str(task.id)),
        )
    store.register_artifact(task.id, "nested/result.txt", "text/plain")
    return store, workspace, task, content


def test_backup_and_restore_preserve_consistent_database(tmp_path: Path) -> None:
    database = tmp_path / "source.sqlite3"
    backup_directory = tmp_path / "backups"
    _create_database(database)

    backup = create_backup(database, backup_directory)
    restored = tmp_path / "restored.sqlite3"
    restore_database(backup, restored)
    check_database(restored)

    with sqlite3.connect(restored) as connection:
        assert connection.execute("SELECT value FROM parent").fetchone()[0] == "kept"
        assert connection.execute("SELECT value FROM child").fetchone()[0] == "related"
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    assert stat.S_IMODE(restored.stat().st_mode) == 0o600


def test_backup_refuses_symlink_database_and_existing_backup(tmp_path: Path) -> None:
    database = tmp_path / "source.sqlite3"
    _create_database(database)
    link = tmp_path / "linked.sqlite3"
    link.symlink_to(database)
    backup_directory = tmp_path / "backups"
    backup = create_backup(database, backup_directory)

    with pytest.raises(ValueError, match="regular file"):
        create_backup(link, backup_directory)
    with pytest.raises(FileExistsError, match="overwrite"):
        restore_database(backup, backup)


def test_integrity_check_rejects_non_database_file(tmp_path: Path) -> None:
    invalid = tmp_path / "invalid.sqlite3"
    invalid.write_text("not sqlite", encoding="utf-8")
    with pytest.raises(sqlite3.DatabaseError):
        check_database(invalid)


def test_restore_refuses_existing_destination(tmp_path: Path) -> None:
    database = tmp_path / "source.sqlite3"
    _create_database(database)
    backup = create_backup(database, tmp_path / "backups")
    destination = tmp_path / "existing.sqlite3"
    destination.write_text("preserve", encoding="utf-8")

    with pytest.raises(FileExistsError, match="overwrite"):
        restore_database(backup, destination)
    assert destination.read_text(encoding="utf-8") == "preserve"


def test_retention_defaults_to_dry_run_and_only_targets_expired_backups(
    tmp_path: Path,
) -> None:
    backup_directory = tmp_path / "backups"
    backup_directory.mkdir()
    old = backup_directory / "devforge-backup-old.sqlite3"
    recent = backup_directory / "devforge-backup-recent.sqlite3"
    unrelated = backup_directory / "customer-data.sqlite3"
    linked = backup_directory / "devforge-backup-link.sqlite3"
    for path in (old, recent, unrelated):
        path.write_text("data", encoding="utf-8")
    linked.symlink_to(old)
    now = datetime.now(UTC)
    old_time = (now - timedelta(days=10)).timestamp()
    os.utime(old, (old_time, old_time))

    dry_run = prune_backups(backup_directory, 7, now=now)
    assert dry_run == [old]
    assert old.exists()

    removed = prune_backups(backup_directory, 7, apply=True, now=now)
    assert removed == [old]
    assert not old.exists()
    assert recent.exists()
    assert unrelated.exists()
    assert linked.is_symlink()


def test_pruning_requires_positive_retention_age(tmp_path: Path) -> None:
    backup_directory = tmp_path / "backups"
    backup_directory.mkdir()
    with pytest.raises(ValueError, match="positive"):
        prune_backups(backup_directory, 0)


def test_cli_checks_and_restores_without_overwriting(tmp_path: Path, capsys) -> None:
    database = tmp_path / "source.sqlite3"
    backup_directory = tmp_path / "backups"
    _create_database(database)
    assert main(["backup", str(database), str(backup_directory)]) == 0
    backup = next(backup_directory.glob("devforge-backup-*.sqlite3"))
    assert main(["check", str(backup)]) == 0
    destination = tmp_path / "recovered.sqlite3"
    assert main(["restore", str(backup), str(destination)]) == 0
    assert main(["restore", str(backup), str(destination)]) == 2
    assert "Refusing to overwrite" in capsys.readouterr().err


def test_application_backup_and_restore_preserve_tasks_artifacts_and_workspace_files(
    tmp_path: Path,
) -> None:
    source_directory = tmp_path / "source-data"
    source_store, workspace, task, content = _create_application_data(source_directory)
    empty_workspace = source_store.create_workspace("Empty workspace")
    staging_file = source_directory / ".artifact-staging" / "pending" / "file.bin"
    staging_file.parent.mkdir(parents=True)
    staging_file.write_bytes(b"staged recovery data")
    backup = create_application_backup(source_directory, tmp_path / "backups")
    restored_directory = restore_application_backup(backup, tmp_path / "restored-data")

    restored_store = Store(
        restored_directory,
        restored_directory / "devforge.sqlite3",
        restored_directory / "workspaces",
    )
    restored_store.initialize()
    restored_task = restored_store.get_task(task.id)
    assert restored_task is not None
    assert restored_task.status is TaskStatus.REVIEW
    assert restored_store.read_workspace_file(
        workspace.id, "nested/result.txt"
    ) == content
    artifacts = restored_store.list_artifacts(task.id)
    assert len(artifacts) == 1
    assert artifacts[0].size_bytes == len(content)
    assert artifacts[0].sha256 == hashlib.sha256(content).hexdigest()
    preview = restored_store.preview_artifact(artifacts[0].id)
    assert preview is not None and preview.content == content.decode()
    assert (
        restored_directory / ".artifact-staging" / "pending" / "file.bin"
    ).read_bytes() == b"staged recovery data"
    assert (
        restored_directory / "workspaces" / str(empty_workspace.id)
    ).is_dir()
    assert source_store.read_workspace_file(
        workspace.id, "nested/result.txt"
    ) == content


def test_application_backup_refuses_active_leases_and_symlinked_workspace_files(
    tmp_path: Path,
) -> None:
    data_directory = tmp_path / "data"
    store, workspace, task, _ = _create_application_data(data_directory)
    active_task = store.create_queued_task(workspace.id, "Must not snapshot active work")
    assert store.acquire_task_lease(active_task.id, "backup-test-worker", ttl_seconds=60)
    with pytest.raises(ValueError, match="Stop the API and worker"):
        create_application_backup(data_directory, tmp_path / "active-backups")
    store.release_task_lease(active_task.id, "backup-test-worker")
    with store._connect() as connection:
        connection.execute(
            "UPDATE tasks SET status = ? WHERE id = ?",
            (TaskStatus.CANCELLED.value, str(active_task.id)),
        )

    workspace_directory = data_directory / "workspaces" / str(workspace.id)
    outside = tmp_path / "outside.txt"
    outside.write_text("must remain untouched", encoding="utf-8")
    (workspace_directory / "link.txt").symlink_to(outside)
    with pytest.raises(ValueError, match="regular"):
        create_application_backup(data_directory, tmp_path / "symlink-backups")
    assert outside.read_text(encoding="utf-8") == "must remain untouched"
    assert store.get_task(task.id) is not None


def test_application_restore_rejects_tampered_manifest_and_existing_destination(
    tmp_path: Path,
) -> None:
    source_directory = tmp_path / "source-data"
    _create_application_data(source_directory)
    backup = create_application_backup(source_directory, tmp_path / "backups")
    existing_destination = tmp_path / "existing-data"
    existing_destination.mkdir()
    marker = existing_destination / "keep.txt"
    marker.write_text("preserve", encoding="utf-8")
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        restore_application_backup(backup, existing_destination)
    assert marker.read_text(encoding="utf-8") == "preserve"

    manifest_path = backup / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][0]["path"] = "../outside"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    destination = tmp_path / "restored-data"
    with pytest.raises(ValueError, match="unsafe path"):
        restore_application_backup(backup, destination)
    assert not destination.exists()


def test_application_backup_cli_creates_and_restores_validated_data(
    tmp_path: Path, capsys
) -> None:
    source_directory = tmp_path / "source-data"
    _, workspace, task, content = _create_application_data(source_directory)
    backup_directory = tmp_path / "backups"
    assert main(
        ["backup-app", str(source_directory), str(backup_directory)]
    ) == 0
    backup = next(backup_directory.glob("devforge-app-backup-*"))
    restored_directory = tmp_path / "restored-data"
    assert main(["restore-app", str(backup), str(restored_directory)]) == 0
    restored_store = Store(
        restored_directory,
        restored_directory / "devforge.sqlite3",
        restored_directory / "workspaces",
    )
    restored_store.initialize()
    assert restored_store.read_workspace_file(
        workspace.id, "nested/result.txt"
    ) == content
    assert restored_store.get_task(task.id) is not None
    assert "restored to new directory" in capsys.readouterr().out
