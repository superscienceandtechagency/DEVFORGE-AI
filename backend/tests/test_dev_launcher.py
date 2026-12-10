from __future__ import annotations

import os
import signal
import socket
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _http_ready(port: int, path: str, timeout_seconds: float = 15.0) -> bool:
    import urllib.request

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}{path}",
                timeout=1,
            ) as response:
                if response.status == 200:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


def _port_available(port: int) -> bool:
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def test_dev_launcher_starts_api_and_frontend_when_worker_is_unavailable(tmp_path: Path) -> None:
    api_port = _free_port()
    web_port = _free_port()
    while web_port == api_port:
        web_port = _free_port()

    fake_python = tmp_path / "fake-worker-python"
    fake_python.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake_python.chmod(0o755)

    env = os.environ.copy()
    env.update(
        {
            "DEVFORGE_AUTH_PASSWORD": "DEVFORGE-LOCAL-TEST-ONLY-20261207-32CHAR",
            "DEVFORGE_API_PORT": str(api_port),
            "DEVFORGE_WEB_PORT": str(web_port),
            "DEVFORGE_DATA_DIR": str(tmp_path / "data"),
            "DEVFORGE_OPENHANDS_PYTHON": str(fake_python),
        }
    )

    process = subprocess.Popen(
        ["bash", "scripts/dev.sh"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        assert _http_ready(api_port, "/api/v1/health")
        assert _http_ready(web_port, "/")
    finally:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if _port_available(api_port) and _port_available(web_port):
                break
            time.sleep(0.1)
        assert _port_available(api_port)
        assert _port_available(web_port)


def test_dev_launcher_reports_occupied_port(tmp_path: Path) -> None:
    occupied = socket.socket()
    occupied.bind(("127.0.0.1", 0))
    occupied.listen()
    occupied_port = int(occupied.getsockname()[1])
    web_port = _free_port()
    while web_port == occupied_port:
        web_port = _free_port()

    env = os.environ.copy()
    env.update(
        {
            "DEVFORGE_AUTH_PASSWORD": "DEVFORGE-LOCAL-TEST-ONLY-20261207-32CHAR",
            "DEVFORGE_API_PORT": str(occupied_port),
            "DEVFORGE_WEB_PORT": str(web_port),
            "DEVFORGE_DATA_DIR": str(tmp_path / "data"),
            "DEVFORGE_OPENHANDS_PYTHON": str(tmp_path / "missing-worker-python"),
            "DEVFORGE_NO_BROWSER": "1",
        }
    )
    try:
        result = subprocess.run(
            ["bash", "scripts/dev.sh"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
    finally:
        occupied.close()

    assert result.returncode != 0
    assert f"DEVFORGE port {occupied_port} is already in use" in result.stderr
