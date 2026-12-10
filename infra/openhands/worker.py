from __future__ import annotations

import argparse
import json
import os
import platform
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from uuid import UUID

try:
    from openhands.sdk import LLM, Conversation, RemoteConversation
    from openhands.sdk.event.base import Event
    from openhands.sdk.event.llm_convertible.action import ActionEvent
    from openhands.sdk.utils.command import execute_command
    from openhands.tools.preset.default import get_default_agent
    from openhands.workspace import DockerWorkspace
    from openhands.workspace.docker.workspace import (
        check_port_available,
        find_available_tcp_port,
    )
except ModuleNotFoundError:  # pragma: no cover - optional runtime dependency
    LLM = None  # type: ignore[assignment]
    Conversation = None  # type: ignore[assignment]
    RemoteConversation = None  # type: ignore[assignment]
    Event = object  # type: ignore[assignment]
    ActionEvent = None  # type: ignore[assignment]
    get_default_agent = None  # type: ignore[assignment]
    DockerWorkspace = None  # type: ignore[assignment]
    execute_command = None  # type: ignore[assignment]
    check_port_available = None  # type: ignore[assignment]
    find_available_tcp_port = None  # type: ignore[assignment]
from pydantic import SecretStr

AGENT_SERVER_STATE_DIRECTORIES = frozenset({".git", "bash_events", "conversations"})
AGENT_SERVER_STARTUP_TIMEOUT_SECONDS = 120.0
AGENT_SERVER_CPU_LIMIT = "2"
AGENT_SERVER_MEMORY_LIMIT = "2g"
AGENT_SERVER_PIDS_LIMIT = "256"
OPENHANDS_CONTEXT_TOKENS = 16384

if TYPE_CHECKING:
    from devforge_api.models import Task
    from devforge_api.store import Store


DockerWorkspaceBase = DockerWorkspace if DockerWorkspace is not None else object


class DevForgeDockerWorkspace(DockerWorkspaceBase):
    def _start_container(self, image: str, context: object) -> None:
        if DockerWorkspace is None or execute_command is None:
            raise RuntimeError("OpenHands DockerWorkspace dependencies are not installed")
        self._image_name = image
        if self.host_port is None:
            self.host_port = find_available_tcp_port()
        else:
            self.host_port = int(self.host_port)
        if self.host_port <= 0 or not check_port_available(self.host_port):
            raise RuntimeError("No available loopback Agent Server port")
        if execute_command(["docker", "version"]).returncode != 0:
            raise RuntimeError("Docker is not available")

        flags: list[str] = []
        for key in self.forward_env:
            if key in os.environ:
                flags += ["-e", f"{key}={os.environ[key]}"]
        for volume in self.volumes:
            raise RuntimeError("Agent Server host volumes are not allowed")

        network = os.getenv("DEVFORGE_AGENT_NETWORK")
        if not network:
            raise RuntimeError("DEVFORGE_AGENT_NETWORK is required")
        ollama_proxy = os.getenv("DEVFORGE_OLLAMA_PROXY_URL")
        if ollama_proxy != "http://ollama-proxy:11434":
            raise RuntimeError("DEVFORGE_OLLAMA_PROXY_URL is not allowlisted")

        run_cmd = [
            "docker",
            "run",
            "-d",
            "--platform",
            self.platform,
            "--rm",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--cpus",
            AGENT_SERVER_CPU_LIMIT,
            "--memory",
            AGENT_SERVER_MEMORY_LIMIT,
            "--memory-swap",
            AGENT_SERVER_MEMORY_LIMIT,
            "--pids-limit",
            AGENT_SERVER_PIDS_LIMIT,
            "--network",
            network,
            "--name",
            f"agent-server-{uuid.uuid4()}",
            *flags,
            image,
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
        ]
        proc = execute_command(run_cmd)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Failed to create isolated Agent Server: {proc.stderr}"
            )
        self._container_id = proc.stdout.strip()
        self._verify_create_time_container(self._container_id)
        ip_proc = execute_command(
            [
                "docker",
                "inspect",
                "--format",
                "{{(index .NetworkSettings.Networks \"devforge-agent-runtime\").IPAddress}}",
                self._container_id,
            ]
        )
        if ip_proc.returncode != 0:
            raise RuntimeError("Could not determine the Agent Server internal IP")
        agent_ip = ip_proc.stdout.strip()
        if not re.fullmatch(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}", agent_ip):
            raise RuntimeError("Invalid Agent Server internal IP")
        object.__setattr__(self, "host", f"http://{agent_ip}:8000")
        session_api_key = os.environ.get(
            "OH_SESSION_API_KEYS_0",
            os.environ.get("SESSION_API_KEY"),
        )
        object.__setattr__(self, "api_key", session_api_key)
        self._wait_for_health(timeout=self.health_check_timeout)

    def _verify_create_time_container(self, container_id: str) -> None:
        proc = execute_command(
            [
                "docker",
                "inspect",
                "--format",
                "{{json .HostConfig}}",
                container_id,
            ]
        )
        if proc.returncode != 0:
            raise RuntimeError("Could not inspect Agent Server at creation")
        try:
            host_config = json.loads(proc.stdout)
        except json.JSONDecodeError as error:
            raise RuntimeError("Invalid Agent Server Docker HostConfig") from error
        expected_networks = host_config.get("NetworkMode")
        if expected_networks != os.getenv("DEVFORGE_AGENT_NETWORK"):
            raise RuntimeError("Agent Server is attached to an unexpected network")
        if (
            host_config.get("NanoCpus") != 2_000_000_000
            or host_config.get("Memory") != 2 * 1024**3
            or host_config.get("MemorySwap") != 2 * 1024**3
            or host_config.get("PidsLimit") != 256
            or host_config.get("Privileged")
            or host_config.get("Binds")
        ):
            raise RuntimeError("Agent Server create-time isolation is incomplete")


def required_environment(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


def _ensure_agent_server_api_key() -> str:
    key = os.getenv("OH_SESSION_API_KEYS_0") or os.getenv("SESSION_API_KEY")
    if not key:
        key = secrets.token_urlsafe(32)
    os.environ["OH_SESSION_API_KEYS_0"] = key
    return key


class OpenHandsWorker:
    def __init__(
        self,
        store: Store,
        llm: LLM,
        server_image: str,
        task_timeout_seconds: int = 300,
        docker_client: object | None = None,
    ) -> None:
        from devforge_api.models import TaskStatus

        if re.fullmatch(r".+@sha256:[0-9a-f]{64}", server_image) is None:
            raise ValueError("OPENHANDS_SERVER_IMAGE must be pinned by digest")
        if task_timeout_seconds < 1:
            raise ValueError("Task timeout must be a positive number of seconds")
        self.store = store
        self.llm = llm
        self.server_image = server_image
        self.task_timeout_seconds = task_timeout_seconds
        self._task_status = TaskStatus
        self.worker_id = os.getenv(
            "DEVFORGE_WORKER_ID", f"worker-{socket.gethostname()}-{os.getpid()}"
        )
        if docker_client is None:
            try:
                import docker

                docker_client = docker.from_env()
            except ImportError as error:
                raise RuntimeError("The OpenHands worker requires the Docker SDK") from error
        self.docker_client = docker_client
        self.stop_requested = threading.Event()

    def run_once(self) -> Task | None:
        import docker

        try:
            self.docker_client.ping()
            self._require_cached_image()
        except docker.errors.DockerException as error:
            self.store.heartbeat_worker(
                self.worker_id,
                status="degraded",
                detail=type(error).__name__,
            )
            raise RuntimeError("Worker cannot reach the Docker daemon") from error
        except RuntimeError as error:
            self.store.heartbeat_worker(
                self.worker_id,
                status="degraded",
                detail=type(error).__name__,
            )
            raise
        self._cleanup_expired_agent_servers()
        self.store.reconcile_artifact_promotions()
        self.store.reconcile_stale_task_leases()
        self.store.heartbeat_worker(self.worker_id, status="ready")
        self._process_approved_patch_application()
        self._process_verification_requests()
        lease_ttl = max(30, self.task_timeout_seconds)
        task = self.store.claim_next_queued_task(
            worker_id=self.worker_id,
            lease_ttl_seconds=lease_ttl,
        )
        if task is None:
            return None

        self.store.heartbeat_worker(self.worker_id, status="busy")
        fencing_token = self.store.issue_worker_fencing_token(self.worker_id)
        try:
            self._run_task(task, self.worker_id, fencing_token)
        except (
            RuntimeError,
            OSError,
            PermissionError,
            TypeError,
            ValueError,
            TimeoutError,
        ) as error:
            current = self.store.get_task(task.id)
            if current is not None and current.status in {
                self._task_status.STARTING,
                self._task_status.RUNNING,
                self._task_status.VERIFYING,
                self._task_status.REVIEW,
            }:
                try:
                    if self.store.retry_task_after_worker_error(
                        task.id,
                        self.worker_id,
                        max_retries=2,
                    ):
                        return
                except PermissionError:
                    pass
                try:
                    self.store.transition_task(
                        task.id,
                        self._task_status.FAILED,
                        worker_id=self.worker_id,
                    )
                except PermissionError:
                    pass
            frames = traceback.extract_tb(error.__traceback__)
            failure_location = (
                f"{Path(frames[-1].filename).name}:{frames[-1].lineno}"
                if frames
                else "unknown"
            )
            try:
                self.store.record_task_event(
                    task.id,
                    "worker_failed",
                    "OpenHands worker failed; see local worker diagnostics",
                    {
                        "error_type": type(error).__name__,
                        "failure_location": failure_location,
                    },
                    worker_id=self.worker_id,
                )
            except PermissionError:
                pass
            raise RuntimeError(
                f"OpenHands worker failed task {task.id} ({type(error).__name__})"
            ) from None
        finally:
            self.store.release_task_lease(task.id, self.worker_id)
            status = "stopping" if self.stop_requested.is_set() else "ready"
            self.store.heartbeat_worker(self.worker_id, status=status)
        return self.store.get_task(task.id)

    def _process_approved_patch_application(self) -> None:
        for patch in self.store.list_worker_pending_patches():
            root = self.store.get_workspace_directory(patch.workspace_id)
            root_resolved = root.resolve(strict=True)
            changed_files: list[str] = []
            for match in re.finditer(
                r"^diff --git a/(.+) b/(.+)$",
                patch.diff_text,
                flags=re.MULTILINE,
            ):
                relative = match.group(2)
                if (
                    relative.startswith("/")
                    or ".." in PurePosixPath(relative).parts
                    or "\x00" in relative
                    or "\\" in relative
                ):
                    self.store.mark_patch_application_failed(
                        patch.id,
                        self.worker_id,
                        "Patch contains an unsafe workspace path",
                    )
                    break
                target = (root_resolved / PurePosixPath(relative)).resolve(strict=False)
                if not target.is_relative_to(root_resolved):
                    self.store.mark_patch_application_failed(
                        patch.id,
                        self.worker_id,
                        "Patch target escapes the managed workspace",
                    )
                    break
                if target.exists() and target.is_symlink():
                    self.store.mark_patch_application_failed(
                        patch.id,
                        self.worker_id,
                        "Patch target is a symlink",
                    )
                    break
                changed_files.append(relative)
            else:
                if not changed_files:
                    self.store.mark_patch_application_failed(
                        patch.id,
                        self.worker_id,
                        "Patch contains no bounded file changes",
                    )
                    continue
                try:
                    check = subprocess.run(
                        ["git", "-C", str(root_resolved), "apply", "--check", "-"],
                        input=patch.diff_text,
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    if check.returncode != 0:
                        raise RuntimeError(
                            f"Patch preflight failed: {check.stderr.strip()[:500]}"
                        )
                    applied = subprocess.run(
                        ["git", "-C", str(root_resolved), "apply", "-"],
                        input=patch.diff_text,
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    if applied.returncode != 0:
                        raise RuntimeError(
                            f"Patch application failed: {applied.stderr.strip()[:500]}"
                        )
                    self.store.mark_patch_applied(
                        patch.id,
                        self.worker_id,
                        changed_files,
                    )
                except (OSError, subprocess.SubprocessError, RuntimeError) as error:
                    self.store.mark_patch_application_failed(
                        patch.id,
                        self.worker_id,
                        type(error).__name__ + ": " + str(error),
                    )

    def _process_verification_requests(self) -> None:
        allowlist = {
            "pytest",
            "python",
            "python3",
            "npm",
            "npx",
            "git",
            "ruff",
        }
        for request in self.store.list_pending_verification_requests():
            if not self.store.mark_verification_request_running(request["id"]):
                continue
            patch = self.store.get_patch(UUID(request["patch_id"]))
            root = self.store.get_workspace_directory(patch.workspace_id)
            root_resolved = root.resolve(strict=True)
            try:
                argv = shlex.split(request["command"])
                if not argv or argv[0] not in allowlist:
                    raise PermissionError(
                        "Verification command is outside the approved allowlist"
                    )
                executable = (
                    sys.executable
                    if argv[0] in {"python", "python3"}
                    else shutil.which(argv[0])
                )
                if executable is None:
                    raise RuntimeError("Verification executable is unavailable")
                argv[0] = executable
                started = time.monotonic()
                try:
                    result = subprocess.run(
                        argv,
                        cwd=root_resolved,
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=600,
                        env={
                            "PATH": os.environ.get("PATH", ""),
                            "HOME": os.environ.get("HOME", ""),
                            "LANG": "C.UTF-8",
                            "LC_ALL": "C.UTF-8",
                        },
                    )
                    duration = time.monotonic() - started
                    status_name = "PASS" if result.returncode == 0 else "FAIL"
                    output = (
                        f"duration_seconds={duration:.3f}\n"
                        f"stdout:\n{result.stdout}\n"
                        f"stderr:\n{result.stderr}"
                    )
                    self.store.record_verification(
                        patch.id,
                        status_name,
                        request["command"],
                        result.returncode,
                        output[:100_000],
                        worker_id=self.worker_id,
                    )
                except subprocess.TimeoutExpired as error:
                    stdout = error.stdout.decode() if isinstance(error.stdout, bytes) else (error.stdout or "")
                    stderr = error.stderr.decode() if isinstance(error.stderr, bytes) else (error.stderr or "")
                    self.store.record_verification(
                        patch.id,
                        "TIMEOUT",
                        request["command"],
                        None,
                        f"stdout:\n{stdout}\nstderr:\n{stderr}",
                        worker_id=self.worker_id,
                    )
            except (OSError, subprocess.SubprocessError, RuntimeError, PermissionError) as error:
                self.store.record_verification(
                    patch.id,
                    "BLOCKED",
                    request["command"],
                    None,
                    f"{type(error).__name__}: {error!s}",
                    worker_id=self.worker_id,
                )
            finally:
                self.store.mark_verification_request_finished(request["id"])

    def _cleanup_expired_agent_servers(self) -> None:
        import docker

        for container_id in self.store.expired_task_agent_server_ids():
            try:
                container = self.docker_client.containers.get(container_id)
                container.remove(force=True)
            except docker.errors.NotFound:
                continue
            except docker.errors.DockerException as error:
                raise RuntimeError(
                    "Could not clean up an expired OpenHands Agent Server"
                ) from error

    def _require_cached_image(self) -> None:
        image_is_cached = any(
            self.server_image in (image.attrs.get("RepoDigests") or [])
            or self.server_image in (image.attrs.get("RepoTags") or [])
            for image in self.docker_client.images.list()
        )
        if not image_is_cached:
            raise RuntimeError(
                "Pinned Agent Server image is not available locally; "
                "the worker will not pull images"
            )

    def _run_task(self, task: Task, worker_id: str, fencing_token: int) -> None:
        if DockerWorkspace is None or get_default_agent is None:
            raise RuntimeError("OpenHands SDK dependencies are not installed")

        self.store.assert_task_lease(task.id, worker_id)
        self.store.get_workspace_directory(task.workspace_id)
        if self.store.list_workspace_files(task.workspace_id):
            raise RuntimeError(
                "OpenHands input transfer is disabled until workspace file intake "
                "and secret filtering are implemented"
            )

        self.store.record_task_event(
            task.id,
            "worker_starting",
            "Starting isolated OpenHands Agent Server for the managed workspace",
            {"server_image": self.server_image},
            worker_id=worker_id,
        )
        cancelled = False
        timed_out = False
        with self._isolated_workspace() as workspace:
            container_id = workspace._container_id
            if not container_id:
                raise RuntimeError("DockerWorkspace did not expose its container ID")
            self.store.record_task_event(
                task.id,
                "agent_server_started",
                "Pinned Agent Server started without host bind mounts",
                {"container_id": container_id},
                worker_id=worker_id,
            )
            self._verify_container_isolation(container_id)
            agent = get_default_agent(llm=self.llm, cli_mode=True)
            agent = agent.model_copy(
                update={
                    "tools": [
                        tool for tool in agent.tools if tool.name == "file_editor"
                    ]
                }
            )
            if [tool.name for tool in agent.tools] != ["file_editor"]:
                raise RuntimeError("The worker must expose only file_editor")

            unexpected_tools: list[str] = []

            def record_action(event: Event) -> None:
                if not isinstance(event, ActionEvent):
                    return
                tool_name = event.tool_name
                if tool_name not in {"file_editor", "finish"}:
                    unexpected_tools.append(tool_name)
                    return
                if tool_name == "file_editor":
                    action = event.action
                    self.store.record_task_event(
                        task.id,
                        "agent_tool_call",
                        "OpenHands invoked the registered file_editor tool",
                        {
                            "tool": tool_name,
                            "command": str(getattr(action, "command", "")),
                            "path": str(getattr(action, "path", "")),
                        },
                        worker_id=worker_id,
                    )

            conversation: RemoteConversation | None = None
            try:
                candidate = Conversation(
                    agent=agent,
                    workspace=workspace,
                    max_iteration_per_run=8,
                    callbacks=[record_action],
                )
                if Conversation is None or not isinstance(candidate, RemoteConversation):
                    raise RuntimeError(
                        "DockerWorkspace did not create a remote conversation"
                    )
                conversation = candidate
                conversation.send_message(
                    task.prompt
                    + "\n\nUse only the registered file_editor tool. Restrict all "
                    "file access to /workspace. Do not execute commands, access the "
                    "network, or read or write outside /workspace."
                )
                self.store.transition_task(
                    task.id,
                    self._task_status.RUNNING,
                    worker_id=worker_id,
                )
                conversation.run(blocking=False)
                deadline = time.monotonic() + self.task_timeout_seconds
                while True:
                    self._renew_lease(task.id, worker_id, fencing_token)
                    self.store.heartbeat_worker(worker_id, status="busy")
                    if self.store.task_cancel_requested(task.id):
                        conversation.pause()
                        cancelled = True
                        break
                    if self.stop_requested.is_set():
                        conversation.pause()
                        cancelled = True
                        break
                    if time.monotonic() >= deadline:
                        conversation.pause()
                        timed_out = True
                        break
                    execution_status = str(
                        conversation.state.execution_status
                    ).split(".")[-1].lower()
                    if execution_status in {"finished", "error", "stuck"}:
                        break
                    time.sleep(0.5)
                if unexpected_tools:
                    raise RuntimeError("OpenHands invoked an unapproved tool")
                execution_status = str(conversation.state.execution_status).split(".")[-1].lower()
                if not cancelled and not timed_out:
                    if execution_status != "finished":
                        raise RuntimeError(
                            f"OpenHands execution ended with status {execution_status}"
                        )
                    self.store.transition_task(
                        task.id,
                        self._task_status.VERIFYING,
                        worker_id=worker_id,
                    )
                    changed_files = self._collect_outputs(workspace, task)
                    if not changed_files:
                        raise RuntimeError("OpenHands produced no task output files")
                    if self.store.task_cancel_requested(task.id):
                        cancelled = True
                    if not cancelled:
                        self._renew_lease(task.id, worker_id, fencing_token)
                        promoted = self.store.promote_verified_artifacts(
                            task.id,
                            changed_files,
                            worker_id=worker_id,
                        )
                        if not promoted and self.store.task_cancel_requested(task.id):
                            cancelled = True
                        elif promoted:
                            self.store.record_task_event(
                                task.id,
                                "task_verified",
                                "Output files were independently read back and promoted for review",
                                {
                                    "execution_status": execution_status,
                                    "verified_files": str(len(changed_files)),
                                },
                                worker_id=worker_id,
                            )
            finally:
                if conversation is not None:
                    conversation.close()
        if cancelled:
            self.store.transition_task(
                task.id,
                self._task_status.CANCELLED,
                runtime_confirmed_stopped=True,
                worker_id=worker_id,
            )
        elif timed_out:
            self.store.transition_task(
                task.id,
                self._task_status.TIMED_OUT,
                worker_id=worker_id,
            )

    def _collect_outputs(
        self, workspace: DockerWorkspace, task: Task
    ) -> dict[str, bytes]:
        symlink_check = workspace.execute_command(
            "find /workspace -mindepth 1 -type l -print -quit"
        )
        if symlink_check.exit_code != 0:
            raise RuntimeError("Could not inspect Agent Server workspace paths")
        if symlink_check.stdout.strip():
            raise PermissionError("Agent Server workspace contains a symbolic link")

        hardlink_check = workspace.execute_command(
            "find /workspace -type f -links +1 -print -quit"
        )
        if hardlink_check.exit_code != 0:
            raise RuntimeError("Could not inspect Agent Server file links")
        if hardlink_check.stdout.strip():
            raise PermissionError("Agent Server workspace contains a hard-linked file")

        special_check = workspace.execute_command(
            "find /workspace -mindepth 1 ! -type f ! -type d ! -type l -print -quit"
        )
        if special_check.exit_code != 0:
            raise RuntimeError("Could not inspect Agent Server special files")
        if special_check.stdout.strip():
            raise PermissionError("Agent Server workspace contains a special file")

        listing = workspace.execute_command(
            "find /workspace -type f -printf '%P\\0%s\\0'"
        )
        if listing.exit_code != 0:
            raise RuntimeError("Could not enumerate Agent Server workspace files")
        fields = listing.stdout.split("\0")
        if fields and fields[-1] == "":
            fields.pop()
        if len(fields) % 2:
            raise RuntimeError("Agent Server returned malformed workspace metadata")
        if len(fields) // 2 > 500:
            raise ValueError("Agent Server workspace contains too many files")

        remote_files: dict[str, int] = {}
        total_size = 0
        for relative_path, size_text in zip(fields[::2], fields[1::2], strict=True):
            path = PurePosixPath(relative_path)
            if (
                path.is_absolute()
                or not path.parts
                or path.as_posix() != relative_path
                or any(part in {"", ".", ".."} for part in path.parts)
                or len(path.parts) > 32
            ):
                raise ValueError("Agent Server returned an unsafe workspace path")
            if path.parts[0] in AGENT_SERVER_STATE_DIRECTORIES:
                continue
            size = int(size_text)
            if size < 0 or size > 1_000_000:
                raise ValueError("Agent Server output exceeds the safe file-size limit")
            total_size += size
            if total_size > 10_000_000:
                raise ValueError("Agent Server output exceeds the safe transfer limit")
            remote_files[relative_path] = size

        output: dict[str, bytes] = {}
        with tempfile.TemporaryDirectory(prefix="devforge-output-") as directory:
            staging = Path(directory)
            for relative_path, expected_size in remote_files.items():
                destination = staging.joinpath(*PurePosixPath(relative_path).parts)
                destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                result = workspace.file_download(
                    f"/workspace/{relative_path}",
                    destination,
                )
                if not result.success or destination.is_symlink() or not destination.is_file():
                    raise RuntimeError("Could not download an Agent Server output file")
                content = destination.read_bytes()
                if len(content) != expected_size:
                    raise RuntimeError("Downloaded output size does not match Agent Server")
                content.decode("utf-8")
                output[relative_path] = content
        return output

    def _verify_container_isolation(self, container_id: str) -> None:
        import docker

        try:
            result = subprocess.run(
                [
                    "docker",
                    "update",
                    f"--cpus={AGENT_SERVER_CPU_LIMIT}",
                    f"--memory={AGENT_SERVER_MEMORY_LIMIT}",
                    f"--memory-swap={AGENT_SERVER_MEMORY_LIMIT}",
                    f"--pids-limit={AGENT_SERVER_PIDS_LIMIT}",
                    container_id,
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError("Could not apply Agent Server resource limits") from error
        if result.returncode != 0:
            raise RuntimeError("Could not apply Agent Server resource limits")

        try:
            container = self.docker_client.containers.get(container_id)
            container.reload()
        except docker.errors.DockerException as error:
            raise RuntimeError("Could not inspect the Agent Server container") from error
        attributes = container.attrs
        host_config = attributes["HostConfig"]
        if (
            host_config.get("NanoCpus") != 2_000_000_000
            or host_config.get("Memory") != 2 * 1024**3
            or host_config.get("MemorySwap") != 2 * 1024**3
            or host_config.get("PidsLimit") != int(AGENT_SERVER_PIDS_LIMIT)
        ):
            raise RuntimeError("Agent Server resource limits were not enforced")
        if host_config["Privileged"]:
            raise RuntimeError("Agent Server container must not be privileged")
        if host_config["Binds"]:
            raise RuntimeError(
                "Agent Server must not receive host bind mounts"
            )
        mounts = attributes["Mounts"]
        if any(
            "docker.sock" in mount["Source"] or "docker.sock" in mount["Destination"]
            for mount in mounts
        ):
            raise RuntimeError("Agent Server must not receive the Docker socket")

    def _renew_lease(
        self,
        task_id: UUID,
        worker_id: str,
        fencing_token: int,
    ) -> None:
        if not self.store.assert_worker_fencing_token(worker_id, fencing_token):
            raise PermissionError("Worker fencing token is stale")
        if not self.store.heartbeat_task_lease(
            task_id,
            worker_id,
            ttl_seconds=max(30, self.task_timeout_seconds),
        ):
            raise PermissionError("Worker no longer owns the task lease")

    @contextmanager
    def _isolated_workspace(self) -> Iterator[DockerWorkspace]:
        import docker

        _ensure_agent_server_api_key()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind(("0.0.0.0", 0))
                host_port = listener.getsockname()[1]
            with DevForgeDockerWorkspace(
                server_image=self.server_image,
                host=f"http://host.docker.internal:{host_port}",
                host_port=host_port,
                platform="linux/amd64",
                detach_logs=False,
                extra_ports=False,
                enable_gpu=False,
                cleanup_image=False,
                health_check_timeout=AGENT_SERVER_STARTUP_TIMEOUT_SECONDS,
            ) as workspace:
                yield workspace
        except docker.errors.DockerException as error:
            raise RuntimeError("OpenHands Agent Server runtime failed") from error


def build_worker() -> OpenHandsWorker:
    project_root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(project_root / "backend"))
    from devforge_api.store import Store

    if LLM is None:
        raise RuntimeError("OpenHands SDK dependencies are not installed")
    if platform.machine().lower() not in {"x86_64", "amd64"}:
        raise RuntimeError("The pinned Agent Server image is AMD64-only")
    model = required_environment("LLM_MODEL")
    if model != "ollama/qwen2.5-coder:7b":
        raise RuntimeError("The worker is pinned to ollama/qwen2.5-coder:7b")
    base_url = required_environment("LLM_BASE_URL")
    if base_url != "http://ollama-proxy:11434":
        raise RuntimeError(
            "LLM_BASE_URL must use the internal Ollama proxy"
        )
    llm = LLM(
        usage_id="devforge-local-worker",
        model=model,
        base_url=base_url,
        api_key=SecretStr(required_environment("LLM_API_KEY")),
        reasoning_effort="none",
        litellm_extra_body={"num_ctx": OPENHANDS_CONTEXT_TOKENS},
    )
    data_dir = Path(os.environ.get("DEVFORGE_DATA_DIR", "./data")).expanduser().resolve()
    store = Store(data_dir, data_dir / "devforge.sqlite3", data_dir / "workspaces")
    store.initialize()
    docker_client = __import__("docker").from_env()
    docker_client.ping()
    try:
        task_timeout = int(os.getenv("OPENHANDS_TASK_TIMEOUT_SECONDS", "300"))
    except ValueError as error:
        raise RuntimeError("OPENHANDS_TASK_TIMEOUT_SECONDS must be an integer") from error
    worker = OpenHandsWorker(
        store=store,
        llm=llm,
        server_image=required_environment("OPENHANDS_SERVER_IMAGE"),
        task_timeout_seconds=task_timeout,
        docker_client=docker_client,
    )
    worker._require_cached_image()
    _verify_ollama_from_docker(docker_client)
    return worker


def _verify_ollama_from_docker(docker_client: object) -> None:
    import docker

    model = "qwen2.5-coder:7b"
    base_url = required_environment("LLM_BASE_URL")
    try:
        docker_client.images.get("curlimages/curl:8.12.1")
    except docker.errors.DockerException as error:
        raise RuntimeError(
            "The cached curlimages/curl:8.12.1 image is required for Ollama preflight"
        ) from error
    probe = None
    try:
        probe = docker_client.containers.run(
            "curlimages/curl:8.12.1",
            [
                "--fail",
                "--silent",
                "--show-error",
                "--max-time",
                "10",
                f"{base_url}/api/tags",
            ],
            detach=True,
            network="devforge-agent-runtime",
        )
        result = probe.wait(timeout=15)
        if result.get("StatusCode") != 0:
            raise RuntimeError("Docker-to-Ollama connectivity probe failed")
        output = probe.logs(stdout=True, stderr=True)
    except docker.errors.DockerException as error:
        raise RuntimeError("Worker could not reach Ollama from Docker") from error
    finally:
        if probe is not None:
            probe.remove(force=True)
    names = {item["name"] for item in json.loads(output).get("models", [])}
    if model not in names:
        raise RuntimeError(f"Ollama does not expose required model {model}")
    probe = None
    try:
        probe = docker_client.containers.run(
            "curlimages/curl:8.12.1",
            [
                "--fail",
                "--silent",
                "--show-error",
                "--max-time",
                "120",
                "-X",
                "POST",
                "-H",
                "Content-Type: application/json",
                "-d",
                json.dumps(
                    {
                        "model": model,
                        "prompt": "Reply with exactly OK",
                        "stream": False,
                        "options": {
                            "temperature": 0,
                            "num_ctx": OPENHANDS_CONTEXT_TOKENS,
                            "num_predict": 16,
                        },
                    }
                ),
                f"{base_url}/api/generate",
            ],
            detach=True,
            network="devforge-agent-runtime",
        )
        result = probe.wait(timeout=130)
        if result.get("StatusCode") != 0:
            raise RuntimeError("Ollama 16384-context inference probe failed")
        inference = json.loads(probe.logs(stdout=True, stderr=True))
    except docker.errors.DockerException as error:
        raise RuntimeError("Worker could not run an Ollama 16384-context probe") from error
    finally:
        if probe is not None:
            probe.remove(force=True)
    if inference.get("done") is not True:
        raise RuntimeError("Ollama did not finish the 16384-context inference probe")

    probe = None
    try:
        probe = docker_client.containers.run(
            "curlimages/curl:8.12.1",
            [
                "--fail",
                "--silent",
                "--show-error",
                "--max-time",
                "10",
                f"{base_url}/api/ps",
            ],
            detach=True,
            network="devforge-agent-runtime",
        )
        result = probe.wait(timeout=15)
        if result.get("StatusCode") != 0:
            raise RuntimeError("Ollama runner context probe failed")
        ps = json.loads(probe.logs(stdout=True, stderr=True))
    except docker.errors.DockerException as error:
        raise RuntimeError("Worker could not inspect Ollama runner context") from error
    finally:
        if probe is not None:
            probe.remove(force=True)
    runner = next(
        (item for item in ps.get("models", []) if item.get("name") == model),
        None,
    )
    if runner is None or runner.get("context_length") != OPENHANDS_CONTEXT_TOKENS:
        raise RuntimeError(
            "Ollama runner did not load the required 16384-token context"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Local DEVFORGE OpenHands worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process at most one queued task, then exit",
    )
    parser.add_argument(
        "--poll-seconds",
        type=float,
        default=2.0,
        help="Seconds to wait between queue checks",
    )
    args = parser.parse_args()
    if args.poll_seconds <= 0:
        raise ValueError("--poll-seconds must be greater than zero")

    worker = build_worker()
    signal.signal(signal.SIGTERM, lambda *_: worker.stop_requested.set())
    signal.signal(signal.SIGINT, lambda *_: worker.stop_requested.set())
    while not worker.stop_requested.is_set():
        task = worker.run_once()
        if args.once:
            return
        if task is None:
            worker.stop_requested.wait(args.poll_seconds)


if __name__ == "__main__":
    main()
