from __future__ import annotations

import argparse
import ctypes
import errno
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from uuid import UUID

BACKUP_PREFIX = "devforge-backup-"
BACKUP_SUFFIX = ".sqlite3"
APP_BACKUP_PREFIX = "devforge-app-backup-"
APP_BACKUP_MANIFEST = "manifest.json"
APP_DATA_ROOTS = frozenset({"devforge.sqlite3", "workspaces", ".artifact-staging"})


def _require_database(path: Path) -> Path:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Database must be an existing regular file: {path}")
    return path.resolve()


def _check_connection(connection: sqlite3.Connection) -> None:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()
    if integrity is None or integrity[0] != "ok":
        detail = integrity[0] if integrity else "no result"
        raise ValueError(f"SQLite integrity check failed: {detail}")
    foreign_key_error = connection.execute("PRAGMA foreign_key_check").fetchone()
    if foreign_key_error is not None:
        raise ValueError("SQLite foreign-key check failed")


def check_database(database: Path) -> None:
    source = _require_database(database)
    with sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True) as connection:
        _check_connection(connection)


def _backup_to_new_file(source: Path, destination: Path) -> Path:
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Refusing to overwrite existing database: {destination}")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".devforge-database-", suffix=".tmp", dir=destination.parent
    )
    os.fchmod(descriptor, 0o600)
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True) as source_connection:
            with sqlite3.connect(temporary) as destination_connection:
                source_connection.backup(destination_connection)
                _check_connection(destination_connection)
        os.link(temporary, destination)
        return destination
    finally:
        temporary.unlink(missing_ok=True)


def create_backup(database: Path, backup_directory: Path) -> Path:
    source = _require_database(database)
    if backup_directory.is_symlink():
        raise ValueError("Backup directory must not be a symlink")
    backup_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not backup_directory.is_dir():
        raise ValueError("Backup destination is not a directory")
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    destination = backup_directory / f"{BACKUP_PREFIX}{timestamp}{BACKUP_SUFFIX}"
    return _backup_to_new_file(source, destination)


def restore_database(backup: Path, destination: Path) -> Path:
    source = _require_database(backup)
    check_database(source)
    if destination.is_symlink():
        raise ValueError("Restore destination must not be a symlink")
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return _backup_to_new_file(source, destination)


def _require_real_directory(path: Path) -> Path:
    try:
        info = path.lstat()
    except FileNotFoundError as error:
        raise ValueError(f"Application data directory is missing: {path}") from error
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Application data path must be a non-symlink directory: {path}")
    return path


def _require_regular_file(path: Path) -> Path:
    try:
        info = path.lstat()
    except FileNotFoundError as error:
        raise ValueError(f"Application data file is missing: {path}") from error
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Application data must be a regular, unlinked file: {path}")
    return path


def _safe_relative_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if (
        not value
        or path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
        or path.parts[0] not in APP_DATA_ROOTS
    ):
        raise ValueError("Application backup contains an unsafe path")
    return path


def _hash_file(path: Path) -> tuple[int, str]:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    digest = hashlib.sha256()
    size = 0
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"Application data must be a regular file: {path}")
        while chunk := os.read(descriptor, 1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    finally:
        os.close(descriptor)
    return size, digest.hexdigest()


def _copy_file_no_follow(source: Path, destination: Path) -> None:
    source_descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    destination_descriptor: int | None = None
    try:
        source_info = os.fstat(source_descriptor)
        if not stat.S_ISREG(source_info.st_mode) or source_info.st_nlink != 1:
            raise ValueError(f"Application data must be a regular file: {source}")
        destination_descriptor = os.open(
            destination,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
        )
        while chunk := os.read(source_descriptor, 1024 * 1024):
            view = memoryview(chunk)
            while view:
                written = os.write(destination_descriptor, view)
                view = view[written:]
        os.fsync(destination_descriptor)
    finally:
        os.close(source_descriptor)
        if destination_descriptor is not None:
            os.close(destination_descriptor)


def _copy_directory_no_follow(source: Path, destination: Path) -> None:
    _require_real_directory(source)
    destination.mkdir(mode=0o700)
    for current, directories, filenames in os.walk(
        source, topdown=True, followlinks=False
    ):
        source_directory = Path(current)
        relative_directory = source_directory.relative_to(source)
        destination_directory = destination / relative_directory
        for name in directories:
            source_child = source_directory / name
            _require_real_directory(source_child)
            (destination_directory / name).mkdir(mode=0o700)
        for name in filenames:
            source_file = source_directory / name
            _require_regular_file(source_file)
            target_file = destination_directory / name
            _copy_file_no_follow(source_file, target_file)


def _list_application_files(data_root: Path) -> list[tuple[str, Path]]:
    root = _require_real_directory(data_root)
    files = [("devforge.sqlite3", _require_regular_file(root / "devforge.sqlite3"))]
    workspace_directory = _require_real_directory(root / "workspaces")
    for directory_name in ("workspaces", ".artifact-staging"):
        directory = root / directory_name
        if directory_name == ".artifact-staging" and not directory.exists():
            continue
        _require_real_directory(directory)
        for current, directories, filenames in os.walk(
            directory, topdown=True, followlinks=False
        ):
            current_path = Path(current)
            directories.sort()
            filenames.sort()
            for name in directories:
                _require_real_directory(current_path / name)
            for name in filenames:
                file_path = _require_regular_file(current_path / name)
                files.append((file_path.relative_to(root).as_posix(), file_path))
    if not workspace_directory.is_dir():
        raise ValueError("Workspace data directory is invalid")
    return sorted(files, key=lambda item: item[0])


def _manifest_for(data_root: Path) -> dict[str, object]:
    entries = []
    for relative_path, file_path in _list_application_files(data_root):
        size, digest = _hash_file(file_path)
        entries.append(
            {"path": relative_path, "size_bytes": size, "sha256": digest}
        )
    return {"format_version": 1, "files": entries}


def _hash_application_files(data_root: Path) -> dict[str, tuple[int, str]]:
    return {
        relative_path: _hash_file(file_path)
        for relative_path, file_path in _list_application_files(data_root)
    }


def _write_manifest(data_root: Path, manifest: dict[str, object]) -> None:
    destination = data_root / APP_BACKUP_MANIFEST
    descriptor = os.open(
        destination,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
    )
    try:
        payload = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        view = memoryview(payload)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _read_regular_file(path: Path, *, maximum_bytes: int) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > maximum_bytes:
            raise ValueError(f"Application backup file is invalid: {path}")
        chunks = bytearray()
        while chunk := os.read(descriptor, min(1024 * 1024, maximum_bytes + 1)):
            chunks.extend(chunk)
            if len(chunks) > maximum_bytes:
                raise ValueError(f"Application backup file is too large: {path}")
        return bytes(chunks)
    finally:
        os.close(descriptor)


def _load_manifest(backup: Path) -> dict[str, tuple[int, str]]:
    payload = _read_regular_file(backup / APP_BACKUP_MANIFEST, maximum_bytes=16_000_000)
    try:
        document = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Application backup manifest is invalid") from error
    if (
        not isinstance(document, dict)
        or document.get("format_version") != 1
        or not isinstance(document.get("files"), list)
    ):
        raise ValueError("Application backup manifest version is unsupported")
    entries: dict[str, tuple[int, str]] = {}
    for entry in document["files"]:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"path", "size_bytes", "sha256"}
            or not isinstance(entry["path"], str)
            or isinstance(entry["size_bytes"], bool)
            or not isinstance(entry["size_bytes"], int)
            or entry["size_bytes"] < 0
            or not isinstance(entry["sha256"], str)
            or re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]) is None
        ):
            raise ValueError("Application backup manifest entry is invalid")
        relative_path = _safe_relative_path(entry["path"]).as_posix()
        if relative_path in entries:
            raise ValueError("Application backup manifest has duplicate paths")
        entries[relative_path] = (entry["size_bytes"], entry["sha256"])
    if "devforge.sqlite3" not in entries:
        raise ValueError("Application backup is missing required data")
    return entries


def _safe_artifact_file(data_root: Path, workspace_id: str, relative_path: str) -> Path:
    try:
        workspace_uuid = UUID(workspace_id)
    except ValueError as error:
        raise ValueError("Artifact metadata contains an invalid workspace ID") from error
    artifact_path = PurePosixPath(relative_path)
    if (
        not relative_path
        or artifact_path.is_absolute()
        or artifact_path.as_posix() != relative_path
        or not artifact_path.parts
        or any(part in {"", ".", ".."} for part in artifact_path.parts)
    ):
        raise ValueError("Artifact metadata contains an unsafe relative path")
    candidate = data_root / "workspaces" / str(workspace_uuid)
    for part in artifact_path.parts[:-1]:
        candidate = candidate / part
        _require_real_directory(candidate)
    candidate = candidate / artifact_path.parts[-1]
    _require_regular_file(candidate)
    return candidate


def _validate_application_data(data_root: Path) -> None:
    database = _require_database(data_root / "devforge.sqlite3")
    check_database(database)
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
        workspaces = connection.execute("SELECT id FROM workspaces").fetchall()
        rows = connection.execute(
            "SELECT workspace_id, relative_path, size_bytes, sha256 FROM artifacts"
        ).fetchall()
    for (workspace_id,) in workspaces:
        try:
            normalized_id = str(UUID(workspace_id))
        except ValueError as error:
            raise ValueError("Workspace metadata contains an invalid ID") from error
        _require_real_directory(data_root / "workspaces" / normalized_id)
    for workspace_id, relative_path, expected_size, expected_digest in rows:
        artifact = _safe_artifact_file(data_root, workspace_id, relative_path)
        size, digest = _hash_file(artifact)
        if size != expected_size or digest != expected_digest:
            raise ValueError(
                f"Restored artifact does not match its database metadata: {relative_path}"
            )


def _validate_workspace_paths(database: Path, data_root: Path) -> None:
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
        rows = connection.execute("SELECT id, path FROM workspaces").fetchall()
    for workspace_id, stored_path in rows:
        try:
            normalized_id = str(UUID(workspace_id))
        except ValueError as error:
            raise ValueError("Workspace metadata contains an invalid ID") from error
        expected = data_root / "workspaces" / normalized_id
        if stored_path != str(expected):
            raise ValueError("Workspace metadata path does not match managed storage")


def _relocate_workspace_paths(database: Path, data_root: Path) -> None:
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        rows = connection.execute("SELECT id FROM workspaces").fetchall()
        for (workspace_id,) in rows:
            try:
                normalized_id = str(UUID(workspace_id))
            except ValueError as error:
                raise ValueError("Workspace metadata contains an invalid ID") from error
            connection.execute(
                "UPDATE workspaces SET path = ? WHERE id = ?",
                (
                    str(data_root / "workspaces" / normalized_id),
                    workspace_id,
                ),
            )
        _check_connection(connection)


def _verify_application_backup(backup: Path) -> dict[str, tuple[int, str]]:
    root = _require_real_directory(backup)
    unexpected = {
        child.name
        for child in root.iterdir()
        if child.name not in APP_DATA_ROOTS | {APP_BACKUP_MANIFEST}
    }
    if unexpected:
        raise ValueError("Application backup contains unexpected files")
    entries = _load_manifest(root)
    actual = _hash_application_files(root)
    if set(actual) != set(entries):
        raise ValueError("Application backup file list does not match its manifest")
    for path, (size, digest) in entries.items():
        actual_size, actual_digest = actual[path]
        if size != actual_size or digest != actual_digest:
            raise ValueError(f"Application backup hash verification failed: {path}")
    _validate_application_data(root)
    return entries


def _ensure_quiescent_database(database: Path) -> None:
    check_database(database)
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
        active_leases = connection.execute(
            "SELECT count(*) FROM task_leases WHERE lease_expires_at > ?",
            (datetime.now(UTC).isoformat(),),
        ).fetchone()[0]
        active_tasks = connection.execute(
            "SELECT count(*) FROM tasks WHERE status IN ('starting', 'running', 'verifying')"
        ).fetchone()[0]
    if active_leases or active_tasks:
        raise ValueError(
            "Stop the API and worker and wait for active tasks to finish before backing up"
        )


def _rename_directory_noreplace(source: Path, destination: Path) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    renameat2 = getattr(libc, "renameat2", None)
    if renameat2 is None:
        raise OSError(errno.ENOTSUP, "Atomic no-replace directory rename is unavailable")
    renameat2.argtypes = (
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    )
    renameat2.restype = ctypes.c_int
    if renameat2(
        -100,
        os.fsencode(source),
        -100,
        os.fsencode(destination),
        1,
    ) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(destination))


def create_application_backup(data_directory: Path, backup_directory: Path) -> Path:
    source = _require_real_directory(data_directory).resolve()
    database = _require_database(source / "devforge.sqlite3")
    _ensure_quiescent_database(database)
    _validate_workspace_paths(database, source)
    if backup_directory.is_symlink():
        raise ValueError("Backup directory must not be a symlink")
    backup_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    backup_root = _require_real_directory(backup_directory).resolve()
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    destination = backup_root / f"{APP_BACKUP_PREFIX}{timestamp}"
    staging = Path(tempfile.mkdtemp(prefix=".devforge-app-backup-", dir=backup_root))
    try:
        _backup_to_new_file(database, staging / "devforge.sqlite3")
        for directory_name in ("workspaces", ".artifact-staging"):
            source_directory = source / directory_name
            if source_directory.exists() or source_directory.is_symlink():
                _copy_directory_no_follow(
                    source_directory,
                    staging / directory_name,
                )
            elif directory_name == "workspaces":
                raise ValueError("Workspace data directory is missing")
        _validate_application_data(staging)
        _write_manifest(staging, _manifest_for(staging))
        _verify_application_backup(staging)
        _rename_directory_noreplace(staging, destination)
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def restore_application_backup(backup: Path, destination: Path) -> Path:
    source = _require_real_directory(backup)
    entries = _verify_application_backup(source)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Refusing to overwrite existing application data: {destination}")
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if destination.parent.is_symlink():
        raise ValueError("Restore parent directory must not be a symlink")
    destination = destination.parent.resolve() / destination.name
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Refusing to overwrite existing application data: {destination}")
    staging = Path(
        tempfile.mkdtemp(prefix=".devforge-restore-", dir=destination.parent)
    )
    try:
        for relative_path, (expected_size, expected_digest) in entries.items():
            safe_path = _safe_relative_path(relative_path)
            source_file = source.joinpath(*safe_path.parts)
            target_file = staging.joinpath(*safe_path.parts)
            target_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _copy_file_no_follow(source_file, target_file)
            size, digest = _hash_file(target_file)
            if size != expected_size or digest != expected_digest:
                raise ValueError(f"Restored file hash verification failed: {relative_path}")
        (staging / "workspaces").mkdir(mode=0o700, exist_ok=True)
        if (source / ".artifact-staging").exists():
            (staging / ".artifact-staging").mkdir(mode=0o700, exist_ok=True)
        manifest_source = _read_regular_file(
            source / APP_BACKUP_MANIFEST, maximum_bytes=16_000_000
        )
        manifest_target = os.open(
            staging / APP_BACKUP_MANIFEST,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
        )
        try:
            os.write(manifest_target, manifest_source)
            os.fsync(manifest_target)
        finally:
            os.close(manifest_target)
        database = staging / "devforge.sqlite3"
        with sqlite3.connect(database) as connection:
            workspace_ids = connection.execute("SELECT id FROM workspaces").fetchall()
        for (workspace_id,) in workspace_ids:
            try:
                normalized_id = str(UUID(workspace_id))
            except ValueError as error:
                raise ValueError("Workspace metadata contains an invalid ID") from error
            (staging / "workspaces" / normalized_id).mkdir(
                mode=0o700, parents=True, exist_ok=True
            )
        _verify_application_backup(staging)
        _relocate_workspace_paths(database, destination)
        (staging / APP_BACKUP_MANIFEST).unlink()
        _validate_application_data(staging)
        _validate_workspace_paths(database, destination)
        _rename_directory_noreplace(staging, destination)
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def prune_backups(
    backup_directory: Path,
    older_than_days: int,
    *,
    apply: bool = False,
    now: datetime | None = None,
) -> list[Path]:
    if older_than_days <= 0:
        raise ValueError("Retention age must be a positive number of days")
    if backup_directory.is_symlink() or not backup_directory.is_dir():
        raise ValueError("Backup directory must be an existing non-symlink directory")
    cutoff = (now or datetime.now(UTC)) - timedelta(days=older_than_days)
    candidates = sorted(backup_directory.glob(f"{BACKUP_PREFIX}*{BACKUP_SUFFIX}"))
    expired: list[Path] = []
    for candidate in candidates:
        if candidate.is_symlink() or not candidate.is_file():
            continue
        modified = datetime.fromtimestamp(candidate.stat().st_mtime, UTC)
        if modified < cutoff:
            expired.append(candidate)
    if apply:
        for candidate in expired:
            if candidate.is_symlink() or not candidate.is_file():
                raise ValueError(f"Backup changed while pruning: {candidate}")
            candidate.unlink()
    return expired


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Maintain DEVFORGE AI local data")
    subparsers = parser.add_subparsers(dest="command", required=True)

    backup = subparsers.add_parser("backup", help="Create a consistent SQLite backup")
    backup.add_argument("database", type=Path)
    backup.add_argument("backup_directory", type=Path)

    app_backup = subparsers.add_parser(
        "backup-app", help="Back up the database, workspaces, and promotion staging"
    )
    app_backup.add_argument("data_directory", type=Path)
    app_backup.add_argument("backup_directory", type=Path)

    check = subparsers.add_parser("check", help="Run SQLite integrity checks")
    check.add_argument("database", type=Path)

    restore = subparsers.add_parser("restore", help="Restore a backup to a new database file")
    restore.add_argument("backup", type=Path)
    restore.add_argument("destination", type=Path)

    app_restore = subparsers.add_parser(
        "restore-app", help="Restore application data to a new directory"
    )
    app_restore.add_argument("backup", type=Path)
    app_restore.add_argument("destination", type=Path)

    prune = subparsers.add_parser("prune", help="List or remove backups past their retention age")
    prune.add_argument("backup_directory", type=Path)
    prune.add_argument("--older-than-days", type=int, required=True)
    prune.add_argument("--apply", action="store_true", help="Delete listed backups")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            result = create_backup(args.database, args.backup_directory)
            print(f"Backup created and validated: {result}")
        elif args.command == "backup-app":
            result = create_application_backup(args.data_directory, args.backup_directory)
            print(f"Application backup created and validated: {result}")
        elif args.command == "check":
            check_database(args.database)
            print(f"Database integrity and foreign keys are valid: {args.database}")
        elif args.command == "restore":
            result = restore_database(args.backup, args.destination)
            print(f"Validated backup restored to new file: {result}")
        elif args.command == "restore-app":
            result = restore_application_backup(args.backup, args.destination)
            print(f"Validated application data restored to new directory: {result}")
        else:
            expired = prune_backups(
                args.backup_directory,
                args.older_than_days,
                apply=args.apply,
            )
            action = "Removed" if args.apply else "Would remove"
            for path in expired:
                print(f"{action}: {path}")
            if not expired:
                print("No expired DEVFORGE backups found.")
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Maintenance operation failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
