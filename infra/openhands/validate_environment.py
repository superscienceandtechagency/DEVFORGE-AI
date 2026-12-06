import importlib.metadata
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
MODEL = "qwen2.5-coder:7b"
OPENHANDS_VERSION = "1.60.1"
OLLAMA_CURL_IMAGE = "curlimages/curl:8.12.1"


def example_value(name: str) -> str:
    for line in (ROOT / "infra/openhands/.env.example").read_text().splitlines():
        if line.startswith(f"{name}="):
            return line.partition("=")[2].strip()
    raise RuntimeError(f"{name} is missing from infra/openhands/.env.example")


def request_json(
    url: str, payload: dict[str, object] | None = None
) -> dict[str, Any]:
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def windows_host_gateway() -> str:
    result = subprocess.run(
        ["ip", "-4", "route", "show", "default"],
        check=True,
        capture_output=True,
        text=True,
    )
    match = re.search(r"\bdefault via ([0-9.]+)", result.stdout)
    if match is None:
        raise RuntimeError("Could not determine the Windows host gateway from WSL")
    return match.group(1)


def main() -> None:
    for package in (
        "openhands-sdk",
        "openhands-tools",
        "openhands-workspace",
        "openhands-agent-server",
    ):
        version = importlib.metadata.version(package)
        if version != OPENHANDS_VERSION:
            raise RuntimeError(
                f"{package} must be {OPENHANDS_VERSION}; found {version}"
            )
    print(f"PASS OpenHands Python packages: {OPENHANDS_VERSION}")

    gateway = windows_host_gateway()
    ollama_url = f"http://{gateway}:11434"
    tags = request_json(f"{ollama_url}/api/tags")
    model_names = {item["name"] for item in tags.get("models", [])}
    if MODEL not in model_names:
        raise RuntimeError(f"Ollama does not list the required model {MODEL}")
    print(f"PASS WSL-to-Windows Ollama API: {ollama_url}; model present")

    inference = request_json(
        f"{ollama_url}/api/chat",
        {
            "model": MODEL,
            "messages": [{"role": "user", "content": "Reply with exactly OK."}],
            "stream": False,
            "options": {"temperature": 0, "num_predict": 16},
        },
    )
    message = inference.get("message", {})
    if inference.get("done") is not True or not message.get("content", "").strip():
        raise RuntimeError("Ollama inference did not return a completed chat response")
    print("PASS WSL Ollama chat inference (connectivity only; not OpenHands compatibility)")

    model_details = request_json(
        f"{ollama_url}/api/show",
        {"name": MODEL},
    )
    metadata_context = next(
        (
            value
            for key, value in model_details.get("model_info", {}).items()
            if "context_length" in key
        ),
        None,
    )
    runners = request_json(f"{ollama_url}/api/ps").get("models", [])
    runner = next((item for item in runners if item.get("name") == MODEL), None)
    if runner is None:
        raise RuntimeError(f"Ollama did not report a loaded runner for {MODEL}")
    active_context = runner.get("context_length")
    if not isinstance(metadata_context, int) or not isinstance(active_context, int):
        raise TypeError("Ollama did not report both model and active context lengths")
    capabilities = model_details.get("capabilities", [])
    print(
        f"Ollama model context metadata={metadata_context}; "
        f"active runner context={active_context}; capabilities={capabilities}"
    )
    if active_context < 16384:
        print("NOTE Active context is below OpenHands SDK's 16384-token minimum")

    docker = shutil.which("docker.exe")
    if docker is None:
        raise RuntimeError("docker.exe is required from the WSL environment")
    subprocess.run(
        [docker, "--context", "desktop-linux", "info"],
        check=True,
        stdout=subprocess.DEVNULL,
    )

    docker_tags = subprocess.run(
        [
            docker,
            "--context",
            "desktop-linux",
            "run",
            "--rm",
            "--pull=never",
            OLLAMA_CURL_IMAGE,
            "--fail",
            "--silent",
            "--show-error",
            "http://host.docker.internal:11434/api/tags",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    container_model_names = {
        item["name"] for item in json.loads(docker_tags.stdout).get("models", [])
    }
    if MODEL not in container_model_names:
        raise RuntimeError(
            f"Docker container reached Ollama, but did not find {MODEL}"
        )
    print(f"PASS Docker-to-Ollama API via {OLLAMA_CURL_IMAGE}; model present")

    server_image = os.getenv("OPENHANDS_SERVER_IMAGE") or example_value(
        "OPENHANDS_SERVER_IMAGE"
    )
    if re.fullmatch(r".+@sha256:[0-9a-f]{64}", server_image) is None:
        raise RuntimeError("The Agent Server image must be pinned by digest")
    inspected = subprocess.run(
        [
            docker,
            "--context",
            "desktop-linux",
            "image",
            "inspect",
            "--format",
            "{{.Id}}",
            server_image,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    if not inspected.stdout.strip().startswith("sha256:"):
        raise RuntimeError("Docker did not return an image ID for the pinned image")
    print(f"PASS pinned Agent Server image is available: {server_image}")


if __name__ == "__main__":
    main()
