# Agent system

**Status:** OpenHands SDK/Agent Server v1.60.1 and the commit-matched image are pinned. A real authenticated DEVFORGE task passed through the dedicated worker and Agent Server, invoked `file_editor.create`, passed independent verification, and returned its artifact through the API. Broader lifecycle and release acceptance remain open.

## Upstream findings

Official OpenHands documentation describes the Software Agent SDK as a Python API and the Agent Server as REST/WebSocket execution, conversation, tool, and workspace APIs. The pinned SDK's `DockerWorkspace` creates a disposable Agent Server and `RemoteConversation` exchanges actual events over its supported interface. Agent Canvas is the self-hosted control-center/client. This supports a thin adapter rather than copying the upstream agent runtime into DEVFORGE.

Earlier research observed SDK v1.59.0. The current spike selects v1.60.1, whose official tag is commit `e99e5c71ffe440a0b8d74b695f9307a7e34e4bbd`; SDK, tools, workspace, and Agent Server packages are pinned together. OpenHands' OpenAI-compatible `/v1` route was tested but returned JSON in assistant content without structured `tool_calls`. The current smoke configuration instead uses LiteLLM's documented `ollama/` provider at the root Ollama endpoint and explicitly sets `reasoning_effort="none"`.

Compatibility investigation found that the `/v1` and `ollama_chat` routes returned JSON in assistant content or failed on the SDK's default reasoning setting. The installed LiteLLM 1.105.7 provider documentation describes JSON-mode tool-call handling for Ollama models without native function calling. Using its `ollama/` route, the pinned Agent Server produced actual `file_editor.view` and `file_editor.create` actions; the smoke callback captured their names, commands, and paths. No custom bridge, assistant-text-to-action conversion, hosted model, or installed-package patch was used.

The official OpenHands `FileEditorAction` schema still marks `file_text` nullable and optional, although its field description says it is required for `command=create`. The successful model call supplied the exact required text. No installed-package schema patch or Agent Server-side validator weakening was made.

## Integration sequence

1. Keep the reproducible `DockerWorkspace` harness and application worker pinned to SDK/Agent Server v1.60.1 and the `ollama/` route.
2. Maintain the bounded authenticated API acceptance, independent byte/hash checks, and promotion-journal interruption tests as runtime regression evidence.
3. Revalidate actual cancellation, timeout, worker restart, and stale-lease recovery against the final worker image.
4. Expand isolation, authorization, failure/restart, secret-redaction, backup/restore, and cleanup tests before release.
5. Resolve the 4096 active versus 32768 advertised context difference and validate longer-task behavior; do not assume context alone fixes tool use.
6. Audit source, image/dependency licenses, and the exact runtime before release.

## Controls

Use narrow workspace mounts, a disposable workspace where feasible, least privilege, resource/time limits, and explicit cancellation. Do not grant the agent Docker daemon access or use `--privileged` as a convenience; official Docker guidance warns this substantially weakens host isolation. Do not assume a container alone makes arbitrary shell execution safe.

## Acceptance evidence

The minimal disposable-workspace acceptances succeeded: the SDK captured real `file_editor.view` and `file_editor.create` actions, independent checks confirmed exact bytes and `add(2, 3) == 5`, and containers were removed. Separately, authenticated DEVFORGE API acceptance reached task state `review`, recorded an actual tool event, promoted the exact expected bytes via a journaled no-replace path, and returned the artifact through the API. This is bounded application acceptance, not proof of broad task reliability or full phase completion; see `docs/TEST_EVIDENCE.md`.
