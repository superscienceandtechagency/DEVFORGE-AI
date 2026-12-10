from __future__ import annotations

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
from typing import Self
from unittest.mock import patch

from devforge_api.models import TaskStatus
from devforge_api.store import Store

import infra.openhands.worker as worker_module
from infra.openhands.worker import OpenHandsWorker


class FakeWorkspace:
    def __init__(self, listing: str, symlink: str = "") -> None:
        self.listing = listing
        self.symlink = symlink

    def execute_command(self, command: str) -> SimpleNamespace:
        if "-type l" in command:
            return SimpleNamespace(exit_code=0, stdout=self.symlink)
        if "-links +1" in command or "! -type f" in command:
            return SimpleNamespace(exit_code=0, stdout="")
        return SimpleNamespace(exit_code=0, stdout=self.listing)

    def file_download(self, source: str, destination: Path) -> SimpleNamespace:
        destination.write_bytes(b"def add(a, b): return a + b")
        return SimpleNamespace(success=True)


class CollectOutputsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.worker = object.__new__(OpenHandsWorker)
        self.task = SimpleNamespace(workspace_id="disposable")

    def test_excludes_agent_server_state_and_collects_task_output(self) -> None:
        listing = (
            ".git/config\x0092\x00bash_events/command.txt\x0013\x00"
            "conversations/session/events.json\x0017\x00add.py\x0027\x00"
        )
        workspace = FakeWorkspace(listing)
        output = self.worker._collect_outputs(workspace, self.task)

        self.assertEqual(output, {"add.py": b"def add(a, b): return a + b"})

    def test_rejects_symbolic_links(self) -> None:
        workspace = FakeWorkspace("", symlink="/workspace/unsafe")

        with self.assertRaisesRegex(PermissionError, "symbolic link"):
            self.worker._collect_outputs(workspace, self.task)

    def test_rejects_unsafe_relative_paths(self) -> None:
        workspace = FakeWorkspace("../outside.py\x005\x00")

        with self.assertRaisesRegex(ValueError, "unsafe workspace path"):
            self.worker._collect_outputs(workspace, self.task)

    def test_verify_workspace_files_rejects_mismatched_content(self) -> None:
        with TemporaryDirectory(prefix="devforge-verify-") as directory:
            root = Path(directory)
            store = Store(root / "data", root / "data/devforge.sqlite3", root / "data/workspaces")
            store.initialize()
            workspace = store.create_workspace("Verification")
            content = b"def add(a, b): return a + b"
            store.write_workspace_file(workspace.id, "add.py", content)

            with self.assertRaisesRegex(ValueError, "does not match the verified bytes"):
                store.verify_workspace_files(workspace.id, {"add.py": b"def add(a, b): return a - b"})

    def test_promote_verified_artifacts_updates_to_review(self) -> None:
        with TemporaryDirectory(prefix="devforge-promote-") as directory:
            root = Path(directory)
            store = Store(root / "data", root / "data/devforge.sqlite3", root / "data/workspaces")
            store.initialize()
            workspace = store.create_workspace("Promotion")
            task = store.create_queued_task(workspace.id, "Add a function")
            with store._connect() as connection:
                connection.execute(
                    "UPDATE tasks SET status = ? WHERE id = ?",
                    (TaskStatus.VERIFYING.value, str(task.id)),
                )
            content = b"def add(a, b): return a + b"
            artifacts = store.promote_verified_artifacts(task.id, {"add.py": content})

            self.assertEqual(len(artifacts), 1)
            self.assertEqual(artifacts[0].relative_path, "add.py")
            self.assertEqual(store.get_task(task.id).status, TaskStatus.REVIEW)
            self.assertEqual(store.read_workspace_file(workspace.id, "add.py"), content)

    def test_interrupted_artifact_promotion_rolls_forward_from_journal(self) -> None:
        with TemporaryDirectory(prefix="devforge-promote-recovery-") as directory:
            root = Path(directory)
            store = Store(root / "data", root / "data/devforge.sqlite3", root / "data/workspaces")
            store.initialize()
            workspace = store.create_workspace("Promotion recovery")
            task = store.create_queued_task(workspace.id, "Create two files")
            with store._connect() as connection:
                connection.execute(
                    "UPDATE tasks SET status = ? WHERE id = ?",
                    (TaskStatus.VERIFYING.value, str(task.id)),
                )
            files = {"first.txt": b"first", "nested/second.txt": b"second"}
            move_staged_file = store._move_staged_file
            moved = 0

            def interrupt_after_one(
                staging: Path, destination: Path, relative_path: str
            ) -> None:
                nonlocal moved
                if moved == 1:
                    raise RuntimeError("simulated interruption")
                move_staged_file(staging, destination, relative_path)
                moved += 1

            with (
                patch.object(store, "_move_staged_file", side_effect=interrupt_after_one),
                self.assertRaisesRegex(RuntimeError, "simulated interruption"),
            ):
                store.promote_verified_artifacts(task.id, files)

            with store._connect() as connection:
                journal_count = connection.execute(
                    "SELECT count(*) FROM artifact_promotion_journal WHERE task_id = ?",
                    (str(task.id),),
                ).fetchone()[0]
                artifact_count = connection.execute(
                    "SELECT count(*) FROM artifacts WHERE task_id = ?",
                    (str(task.id),),
                ).fetchone()[0]
            self.assertEqual(journal_count, 1)
            self.assertEqual(artifact_count, 0)
            self.assertEqual(
                store.read_workspace_file(workspace.id, "first.txt"), files["first.txt"]
            )

            self.assertEqual(store.reconcile_artifact_promotions(), 1)
            self.assertEqual(store.get_task(task.id).status, TaskStatus.REVIEW)
            self.assertEqual(
                store.read_workspace_file(workspace.id, "nested/second.txt"),
                files["nested/second.txt"],
            )
            self.assertEqual(len(store.list_artifacts(task.id)), 2)

    def test_artifact_promotion_does_not_overwrite_existing_workspace_file(self) -> None:
        with TemporaryDirectory(prefix="devforge-promote-conflict-") as directory:
            root = Path(directory)
            store = Store(root / "data", root / "data/devforge.sqlite3", root / "data/workspaces")
            store.initialize()
            workspace = store.create_workspace("Promotion conflict")
            task = store.create_queued_task(workspace.id, "Do not overwrite existing output")
            with store._connect() as connection:
                connection.execute(
                    "UPDATE tasks SET status = ? WHERE id = ?",
                    (TaskStatus.VERIFYING.value, str(task.id)),
                )
            existing = b"pre-existing user content"
            store.write_workspace_file(workspace.id, "result.txt", existing)

            with self.assertRaises(FileExistsError):
                store.promote_verified_artifacts(task.id, {"result.txt": existing})

            self.assertEqual(store.read_workspace_file(workspace.id, "result.txt"), existing)
            self.assertEqual(store.list_artifacts(task.id), [])
            with store._connect() as connection:
                journal_count = connection.execute(
                    "SELECT count(*) FROM artifact_promotion_journal WHERE task_id = ?",
                    (str(task.id),),
                ).fetchone()[0]
            self.assertEqual(journal_count, 0)

    def test_stale_worker_cannot_promote_after_lease_changes_owner(self) -> None:
        with TemporaryDirectory(prefix="devforge-promote-fenced-") as directory:
            root = Path(directory)
            store = Store(root / "data", root / "data/devforge.sqlite3", root / "data/workspaces")
            store.initialize()
            workspace = store.create_workspace("Promotion fencing")
            task = store.create_queued_task(workspace.id, "Fence stale worker output")
            with store._connect() as connection:
                connection.execute(
                    "UPDATE tasks SET status = ? WHERE id = ?",
                    (TaskStatus.VERIFYING.value, str(task.id)),
                )
            self.assertTrue(
                store.acquire_task_lease(task.id, "current-worker", ttl_seconds=60)
            )

            with self.assertRaisesRegex(PermissionError, "no longer owns"):
                store.promote_verified_artifacts(
                    task.id,
                    {"stale.txt": b"stale result"},
                    worker_id="stale-worker",
                )

            self.assertEqual(store.list_artifacts(task.id), [])
            self.assertEqual(store.list_workspace_files(workspace.id), {})
            staging_root = store.data_dir / ".artifact-staging" / str(task.id)
            self.assertFalse(staging_root.exists())

    def test_expired_agent_server_is_removed_without_touching_other_containers(
        self,
    ) -> None:
        container_id = "b" * 64
        removed: list[bool] = []

        class FakeContainer:
            def remove(self, *, force: bool) -> None:
                removed.append(force)

        class FakeContainers:
            def get(self, requested_id: str) -> FakeContainer:
                if requested_id != container_id:
                    raise AssertionError("Unexpected container selected for cleanup")
                return FakeContainer()

        docker_module = ModuleType("docker")
        docker_module.errors = SimpleNamespace(
            DockerException=RuntimeError,
            NotFound=LookupError,
        )
        worker = object.__new__(OpenHandsWorker)
        worker.store = SimpleNamespace(
            expired_task_agent_server_ids=lambda: [container_id]
        )
        worker.docker_client = SimpleNamespace(containers=FakeContainers())

        with patch.dict("sys.modules", {"docker": docker_module}):
            worker._cleanup_expired_agent_servers()

        self.assertEqual(removed, [True])

    def test_isolated_workspace_uses_host_reachable_agent_server_endpoint(self) -> None:
        class FakeDockerWorkspace:
            def __init__(self, **kwargs: object) -> None:
                self.kwargs = kwargs

            def __enter__(self) -> Self:
                return self

            def __exit__(self, *_: object) -> None:
                pass

        docker_module = ModuleType("docker")
        docker_module.errors = SimpleNamespace(DockerException=RuntimeError)
        worker = object.__new__(OpenHandsWorker)
        worker.server_image = "agent-server@sha256:" + "a" * 64
        worker.task_timeout_seconds = 60

        with (
            patch.dict(
                "os.environ",
                {
                    "OH_SESSION_API_KEYS_0": "",
                    "SESSION_API_KEY": "",
                    "DEVFORGE_AGENT_NETWORK": "devforge-agent-runtime",
                    "DEVFORGE_OLLAMA_PROXY_URL": "http://ollama-proxy:11434",
                },
            ),
            patch.dict("sys.modules", {"docker": docker_module}),
            patch.object(worker_module, "DevForgeDockerWorkspace", FakeDockerWorkspace),
            worker._isolated_workspace() as workspace,
        ):
            api_key = os.environ["OH_SESSION_API_KEYS_0"]
            port = workspace.kwargs["host_port"]
            self.assertIsInstance(port, int)
            self.assertGreaterEqual(len(api_key), 40)
            self.assertEqual(
                workspace.kwargs["host"],
                f"http://host.docker.internal:{port}",
            )
            self.assertEqual(
                workspace.kwargs["server_image"], worker.server_image
            )
            self.assertEqual(
                workspace.kwargs["health_check_timeout"],
                worker_module.AGENT_SERVER_STARTUP_TIMEOUT_SECONDS,
            )


class PatchAndVerificationTests(unittest.TestCase):
    def test_worker_applies_approved_patch_in_managed_workspace(self) -> None:
        import subprocess

        with TemporaryDirectory(prefix="devforge-patch-worker-") as directory:
            root = Path(directory)
            store = Store(
                root / "data",
                root / "data/devforge.sqlite3",
                root / "data/workspaces",
            )
            store.initialize()
            workspace = store.create_workspace("Patch test")
            task = store.create_queued_task(
                workspace.id,
                "Add a hello file",
            )
            patch = store.create_patch(
                task.id,
                "HEAD",
                "diff --git a/hello.txt b/hello.txt\n"
                "--- a/hello.txt\n"
                "+++ b/hello.txt\n"
                "@@ -1 +1 @@\n"
                "-old\n"
                "+hello\n",
            )
            store.approve_patch(str(patch.id), "approved")
            store.apply_patch(patch.id)

            target = store.get_workspace_directory(workspace.id)
            subprocess.run(
                ["git", "-C", str(target), "init", "-q"],
                check=True,
            )
            (target / "hello.txt").write_text("old\n", encoding="utf-8")
            worker = object.__new__(OpenHandsWorker)
            worker.store = store
            worker.worker_id = "trusted-patch-worker"
            worker._process_approved_patch_application()

            applied = store.get_patch(patch.id)
            self.assertEqual(applied.applied_status, "applied")
            self.assertEqual(
                (target / "hello.txt").read_text(encoding="utf-8"),
                "hello\n",
            )

    def test_worker_records_real_verification_exit_and_output(self) -> None:

        with TemporaryDirectory(prefix="devforge-verification-worker-") as directory:
            root = Path(directory)
            store = Store(
                root / "data",
                root / "data/devforge.sqlite3",
                root / "data/workspaces",
            )
            store.initialize()
            workspace = store.create_workspace("Verification test")
            task = store.create_queued_task(
                workspace.id,
                "Run verification",
            )
            patch = store.create_patch(task.id, "HEAD", "diff --git a/demo.txt b/demo.txt\n")
            store.create_verification_request(
                patch.id,
                "python -c \"print('verification-ok')\"",
            )

            worker = object.__new__(OpenHandsWorker)
            worker.store = store
            worker.worker_id = "trusted-verification-worker"
            worker._process_verification_requests()

            results = store.list_verifications(patch.id)
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0].status, "PASS")
            self.assertEqual(results[0].exit_code, 0)
            self.assertIn("verification-ok", results[0].output or "")

    def test_existing_agent_server_api_key_is_preserved(self) -> None:
        with patch.dict(
            "os.environ",
            {"OH_SESSION_API_KEYS_0": "configured-session-key", "SESSION_API_KEY": ""},
        ):
            self.assertEqual(
                worker_module._ensure_agent_server_api_key(),
                "configured-session-key",
            )
            self.assertEqual(
                os.environ["OH_SESSION_API_KEYS_0"], "configured-session-key"
            )

    def test_legacy_api_key_is_promoted_to_the_sdk_preferred_variable(self) -> None:
        with patch.dict(
            "os.environ",
            {"OH_SESSION_API_KEYS_0": "", "SESSION_API_KEY": "legacy-session-key"},
        ):
            self.assertEqual(
                worker_module._ensure_agent_server_api_key(), "legacy-session-key"
            )
            self.assertEqual(
                os.environ["OH_SESSION_API_KEYS_0"], "legacy-session-key"
            )

    def test_nonempty_sdk_api_key_takes_precedence_over_legacy_key(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "OH_SESSION_API_KEYS_0": "preferred-session-key",
                "SESSION_API_KEY": "legacy-session-key",
            },
        ):
            self.assertEqual(
                worker_module._ensure_agent_server_api_key(), "preferred-session-key"
            )
            self.assertEqual(
                os.environ["OH_SESSION_API_KEYS_0"], "preferred-session-key"
            )

    def test_generated_agent_server_keys_are_independent_and_not_logged(self) -> None:
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO

        generated: list[str] = []
        output = StringIO()
        for _ in range(2):
            with (
                patch.dict(
                    "os.environ",
                    {"OH_SESSION_API_KEYS_0": "", "SESSION_API_KEY": ""},
                    clear=True,
                ),
                redirect_stdout(output),
                redirect_stderr(output),
            ):
                generated.append(worker_module._ensure_agent_server_api_key())

        self.assertNotEqual(generated[0], generated[1])
        self.assertGreaterEqual(len(generated[0]), 40)
        self.assertGreaterEqual(len(generated[1]), 40)
        self.assertNotIn(generated[0], output.getvalue())
        self.assertNotIn(generated[1], output.getvalue())


class AgentServerIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.worker = object.__new__(OpenHandsWorker)
        self.container = SimpleNamespace(
            attrs={
                "HostConfig": {
                    "NanoCpus": 2_000_000_000,
                    "Memory": 2 * 1024**3,
                    "MemorySwap": 2 * 1024**3,
                    "PidsLimit": 256,
                    "Privileged": False,
                    "Binds": [],
                },
                "Mounts": [],
            }
        )
        self.container.reload = lambda: None
        self.worker.docker_client = SimpleNamespace(
            containers=SimpleNamespace(get=lambda container_id: self.container)
        )

    def test_isolation_applies_and_verifies_agent_server_resource_limits(self) -> None:
        docker_module = ModuleType("docker")
        docker_module.errors = SimpleNamespace(DockerException=RuntimeError)
        result = SimpleNamespace(returncode=0, stdout="", stderr="")
        with (
            patch.dict("sys.modules", {"docker": docker_module}),
            patch.object(worker_module.subprocess, "run", return_value=result) as run,
        ):
            self.worker._verify_container_isolation("agent-container")

        self.assertEqual(
            run.call_args.args[0],
            [
                "docker",
                "update",
                "--cpus=2",
                "--memory=2g",
                "--memory-swap=2g",
                "--pids-limit=256",
                "agent-container",
            ],
        )
        self.assertEqual(run.call_args.kwargs["timeout"], 15)

    def test_isolation_fails_closed_when_resource_limits_cannot_be_applied(
        self,
    ) -> None:
        docker_module = ModuleType("docker")
        docker_module.errors = SimpleNamespace(DockerException=RuntimeError)
        result = SimpleNamespace(returncode=1, stdout="", stderr="unsupported")
        with (
            patch.dict("sys.modules", {"docker": docker_module}),
            patch.object(worker_module.subprocess, "run", return_value=result),
            self.assertRaisesRegex(RuntimeError, "Could not apply Agent Server resource limits"),
        ):
            self.worker._verify_container_isolation("agent-container")

    def test_isolation_fails_closed_when_daemon_reports_missing_limits(self) -> None:
        docker_module = ModuleType("docker")
        docker_module.errors = SimpleNamespace(DockerException=RuntimeError)
        result = SimpleNamespace(returncode=0, stdout="", stderr="")
        for field in ("NanoCpus", "Memory", "MemorySwap", "PidsLimit"):
            with self.subTest(field=field):
                self.container.attrs["HostConfig"][field] = None
                with (
                    patch.dict("sys.modules", {"docker": docker_module}),
                    patch.object(worker_module.subprocess, "run", return_value=result),
                    self.assertRaisesRegex(
                        RuntimeError, "resource limits were not enforced"
                    ),
                ):
                    self.worker._verify_container_isolation("agent-container")
                self.container.attrs["HostConfig"][field] = {
                    "NanoCpus": 2_000_000_000,
                    "Memory": 2 * 1024**3,
                    "MemorySwap": 2 * 1024**3,
                    "PidsLimit": 256,
                }[field]


class WorkerLeaseFencingTests(unittest.TestCase):
    def test_worker_losing_lease_cannot_fail_task_owned_by_another_worker(self) -> None:
        with TemporaryDirectory(prefix="devforge-worker-fencing-") as directory:
            root = Path(directory)
            store = Store(
                root / "data",
                root / "data/devforge.sqlite3",
                root / "data/workspaces",
            )
            store.initialize()
            workspace = store.create_workspace("Worker fencing")
            task = store.create_queued_task(workspace.id, "Fencing regression")
            server_image = "agent-server@sha256:" + "a" * 64

            class FakeImages:
                def list(self) -> list[SimpleNamespace]:
                    return [
                        SimpleNamespace(
                            attrs={"RepoDigests": [server_image], "RepoTags": []}
                        )
                    ]

            class FakeDockerClient:
                images = FakeImages()

                @staticmethod
                def ping() -> None:
                    return None

            worker = OpenHandsWorker(
                store=store,
                llm=None,
                server_image=server_image,
                docker_client=FakeDockerClient(),
            )
            worker.worker_id = "stale-worker"

            def lose_lease(*_: object) -> None:
                store.transition_task(task.id, TaskStatus.RUNNING)
                self.assertTrue(store.release_task_lease(task.id, "stale-worker"))
                self.assertTrue(
                    store.acquire_task_lease(
                        task.id, "current-worker", ttl_seconds=60
                    )
                )
                raise PermissionError("Worker no longer owns the task lease")

            docker_module = ModuleType("docker")
            docker_module.errors = SimpleNamespace(
                DockerException=RuntimeError,
                NotFound=LookupError,
            )
            with (
                patch.dict("sys.modules", {"docker": docker_module}),
                patch.object(worker, "_run_task", side_effect=lose_lease),
                self.assertRaisesRegex(RuntimeError, "OpenHands worker failed task"),
            ):
                worker.run_once()

            current = store.get_task(task.id)
            self.assertIsNotNone(current)
            self.assertEqual(current.status, TaskStatus.RUNNING)
            self.assertNotIn("worker_failed", [event.kind for event in current.events])
            with store._connect() as connection:
                lease = connection.execute(
                    "SELECT worker_id FROM task_leases WHERE task_id = ?",
                    (str(task.id),),
                ).fetchone()
            self.assertEqual(lease["worker_id"], "current-worker")


if __name__ == "__main__":
    unittest.main()
