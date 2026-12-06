# Local environment setup

**Scope:** DEVFORGE local application plus the separate OpenHands spike on Windows + WSL 2 + Docker Desktop + Windows Ollama. The pinned SDK/Agent Server has passed minimal disposable tasks; this is not evidence that OpenHands is integrated into the application or reliable for longer tasks.

## Selected versions and endpoints

| Component | Selected value | Evidence / notes |
|---|---|---|
| WSL distro | Ubuntu 24.04 | Verified in current environment |
| Python | 3.12.3 | Meets OpenHands v1.60.1 requirement `>=3.12` |
| Node.js / npm | 24.21.0 / 11.19.0 | Verified; frontend lint, tests, production build, and a manual local browser/API smoke passed |
| Docker Desktop | 29.9.2 | Verified through the Windows Docker CLI and WSL Docker socket |
| Ollama on Windows | 0.40.13 | Existing Windows installation; no reinstallation was performed |
| Local model | `qwen2.5-coder:7b` | Existing model; no model download was performed |
| OpenHands SDK and Agent Server | 1.60.1 | Matched release pin in `infra/openhands/pyproject.toml` and `uv.lock`; source tag commit `e99e5c71ffe440a0b8d74b695f9307a7e34e4bbd` |

## Start the local application

The current local app requires WSL/Linux, Python 3.12+, `uv`, Node.js 24+, and npm. Docker Desktop and Ollama are not required to run the API/UI in blocked-agent mode.

```bash
export DEVFORGE_AUTH_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
printf 'DEVFORGE local login password: %s\n' "$DEVFORGE_AUTH_PASSWORD"
cd backend
uv sync --frozen --extra dev
cd ../frontend
npm ci
cd ..
bash scripts/dev.sh
```

Open the loopback Vite URL printed by the script (default `http://127.0.0.1:5173`). The API binds to `127.0.0.1:8000`; the Vite development server proxies `/api` to it. The startup script checks for port conflicts, supports distinct `DEVFORGE_API_PORT` and `DEVFORGE_WEB_PORT` overrides, and stops its API process when the frontend exits. The data directory defaults to `./data` and can be changed with `DEVFORGE_DATA_DIR`. `.env.example` contains local defaults only and is not automatically sourced by the script.

Sign in to the dashboard with the password configured above. The password must contain at least 32 characters and is read from the environment, not persisted in the repository. The API issues an HttpOnly, SameSite=Strict cookie with an 8-hour default lifetime; five failed logins lock login for 15 minutes. Keep the service loopback-only; this is a single-operator guard, not multi-user authorization.

The dashboard reports live OpenHands worker readiness from a fresh worker heartbeat. When ready, authenticated submissions enter the persistent queue and execute through the dedicated worker and pinned Agent Server; when unavailable, the API rejects task admission. A real authenticated task has reached review and its independently verified artifact was retrieved through the API. Approval records do not execute actions. Workspace-file backup, broad recovery, security, and release gates remain incomplete. Keep services loopback-only.

The local Compose configuration (`compose.yaml`) builds the API, dedicated OpenHands worker, and static UI; binds the UI host port to loopback; uses digest-pinned images; drops Linux capabilities; and stores application data in a named volume. The API is attached only to an internal network. The worker alone receives Docker daemon access to create the isolated Agent Server; neither API nor Agent Server receives the Docker socket. The frontend is attached to a bridge network for host ingress, which permits frontend-container outbound connectivity (see R-014). The rebuilt stack passed health checks and a real authenticated task returned an independently verified artifact through the API. This local stack is not production-ready; workspace/artifact backup, multi-user authorization, and complete image notices remain outstanding.

The SDK repository requires Python 3.12 or later. Its official Agent Server example uses `DockerWorkspace` with an Agent Server image. The DEVFORGE configuration pins the AMD64 image built from the v1.60.1 release commit by digest in `infra/openhands/.env.example`. The binary reports SDK v1.60.1 and the image build SHA matches the source tag. This verifies image identity, not inference or task behavior. Do not silently substitute a mutable `latest` tag.

For the verified local-model smoke configuration, use the installed LiteLLM `ollama/` provider, model ID `ollama/qwen2.5-coder:7b`, root base URL `http://host.docker.internal:11434` (no `/v1` suffix), a placeholder API key, and `reasoning_effort="none"`. The Agent Server must use `host.docker.internal`, not `127.0.0.1`. LiteLLM's official Ollama provider documentation notes that it can use JSON-mode tool calls when a model does not provide native function calls. With this provider, the pinned Agent Server produced real `file_editor.view` and `file_editor.create` actions; see the acceptance evidence below.

The earlier `/v1/chat/completions` and `ollama_chat` routes returned JSON in assistant content without structured native `tool_calls`; the prompt-mocked route emitted an invalid `create_editor` tool name. LiteLLM's direct `ollama_chat` JSON fallback also could not be activated through the tested OpenHands `litellm_extra_body` path. These failed routes are historical results, not the current smoke configuration. `reasoning_effort="none"` is needed because Ollama 0.40.13 rejected the SDK's default reasoning setting; disabling reasoning alone was not sufficient on the earlier provider route.

## Prepare Python dependencies

From the workspace root:

```bash
export UV_PROJECT_ENVIRONMENT="$HOME/.local/share/devforge-ai/openhands-venv"
uv sync --project infra/openhands --python 3.12
cp -n infra/openhands/.env.example infra/openhands/.env
set -a
source infra/openhands/.env
set +a
```

`uv.lock` fixes the resolved dependency graph. Keep the virtual environment on WSL's Linux filesystem rather than the Windows-mounted workspace; Python package source inspection is significantly slower on `/mnt/d`. Export `UV_PROJECT_ENVIRONMENT` in each shell before running `uv sync` or `uv run`. Keep `infra/openhands/.env` local; `.gitignore` excludes environment files and runtime artifacts. The checked-in example contains only a local placeholder, not a credential.

If Docker Desktop or Ollama is not running, start the existing Windows applications. Do not reinstall Ollama or pull a model as part of routine startup.

## Health checks

Check Ollama from WSL using the current Windows host gateway:

```bash
WINDOWS_HOST=$(ip -4 route show default | awk '{print $3; exit}')
curl --fail --silent --show-error "http://${WINDOWS_HOST}:11434/api/tags"
```

Check the model from a Docker container:

```bash
docker.exe --context desktop-linux run --rm curlimages/curl:8.12.1 \
  --fail --silent --show-error \
  http://host.docker.internal:11434/api/tags
```

Check the local Docker engine and socket:

```bash
docker.exe --context desktop-linux info
test -S /var/run/docker.sock && test -r /var/run/docker.sock && test -w /var/run/docker.sock
```

These are connectivity checks only. They do not prove OpenHands configuration, model compatibility, tool calls, or task success.

Run the reproducible local prerequisite checks from the workspace root after sourcing the example environment:

```bash
set -a
source infra/openhands/.env.example
set +a
"$HOME/.local/share/devforge-ai/openhands-venv/bin/python" \
  infra/openhands/validate_environment.py
```

The validator checks pinned OpenHands package versions, discovers the Windows host gateway from WSL's default route, verifies Ollama tags and a chat inference, reports model metadata and active runner context, checks Docker-to-Ollama access using the already-cached `curlimages/curl:8.12.1` image (`--pull=never`), and inspects the digest-pinned Agent Server image. It never downloads a model or image. A missing cached curl image or Agent Server image fails explicitly. This validates environment prerequisites only, not OpenHands compatibility.

## Startup and shutdown

1. Start Docker Desktop and the existing Ollama application on Windows.
2. Confirm `qwen2.5-coder:7b` is already listed with `ollama list`; do not pull it again if present.
3. Run the WSL and Docker health checks above.
4. Source `infra/openhands/.env.example` and run the checked-in acceptance harness using the pinned WSL virtual environment.
5. Stop the smoke process and verify its temporary Docker workspace is removed. Shut down Docker Desktop/Ollama through their normal application controls when no longer needed.

The checked-in smoke-task command is available from the workspace root:

```bash
set -a
source infra/openhands/.env.example
set +a
OPENHANDS_SUPPRESS_BANNER=1 \
  "$HOME/.local/share/devforge-ai/openhands-venv/bin/python" \
  infra/openhands/smoke_task.py
```

The checked-in harness uses the SDK's `DockerWorkspace`; no host workspace directory is mounted. It uses `cli_mode=True` to disable Browser Use, exposes only `file_editor`, seeds a harmless README in the disposable workspace, and requires the agent to invoke `file_editor.view` followed by `file_editor.create`. It independently verifies the acceptance file's exact UTF-8 bytes and size, then closes the conversation and workspace.

The acceptance task passed using the normal SDK path without `ALLOW_SHORT_CONTEXT_WINDOWS` and without declaring a fabricated `max_input_tokens` value. The SDK did not receive provider context metadata, so its 16384-token minimum could not be evaluated; `/api/ps` still reported an active context of 4096 while the model metadata advertises 32768. The minimal task fit, but the result does not establish long-context task reliability. Ollama's official [context FAQ](https://docs.ollama.com/faq) documents `OLLAMA_CONTEXT_LENGTH` for a Windows server default or `options.num_ctx` for direct API requests. Changing the server configuration requires an operator restart; do not treat context increases as a tool-calling fix.

Keep all services local. Do not disable Windows Firewall or bind the DEVFORGE API to a public interface. If the Windows host gateway changes, recompute it from the WSL default route and update only the local `.env`; keep the Docker endpoint as `host.docker.internal`.

## Context limitation and prior troubleshooting

The current Windows Ollama server is version 0.40.13. WSL, Docker, the pinned OpenHands v1.60.1 packages, and the commit-matched Agent Server image are verified. The successful disposable task used the documented LiteLLM `ollama/` provider at the actual 4096-token active context; the two checked-in acceptance calls independently verified file outputs, real action events, terminal state, and cleanup. The earlier `/v1` and `ollama_chat` tool-call routes failed as documented above.

The early experimental WSL-side worker was not connected to the API. That state is superseded: Compose now starts the dedicated OpenHands worker, which is the only service with Docker daemon access. It starts the pinned Agent Server without mounting the host project workspace, collects real tool events, independently verifies staged output, and promotes it through a durable journal. A real authenticated API task passed and returned its artifact through the API. Browser Use remains deferred.

The worker image requires the Docker CLI because the pinned SDK invokes `docker version` and `docker run`; the Python Docker SDK alone does not satisfy this interface. The worker reaches the published Agent Server through `host.docker.internal`, not its own `127.0.0.1`. These values were verified in the Docker Desktop environment. The API reports OpenHands unavailable when the worker heartbeat is stale or absent; it does not hardcode readiness.

The context discrepancy also remains. The Ollama model advertises 32768 tokens, but `/api/ps` reports 4096. The minimal acceptance did not require a context override, yet longer tasks are unverified. If a larger context is required, use Ollama's documented server configuration or API option, check available memory, restart as necessary, and verify the loaded context directly; do not assume that this alone improves tool-call reliability.
