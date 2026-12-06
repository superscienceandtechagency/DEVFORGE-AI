import os
import platform
import re

from openhands.sdk import LLM, Conversation, RemoteConversation
from openhands.sdk.event.base import Event
from openhands.sdk.event.llm_convertible.action import ActionEvent
from openhands.tools.preset.default import get_default_agent
from openhands.workspace import DockerWorkspace
from pydantic import SecretStr


def required_environment(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


def main() -> None:
    if platform.machine().lower() not in {"x86_64", "amd64"}:
        raise RuntimeError("The pinned Agent Server image is AMD64-only")

    model = required_environment("LLM_MODEL")
    base_url = required_environment("LLM_BASE_URL")
    api_key = required_environment("LLM_API_KEY")
    server_image = required_environment("OPENHANDS_SERVER_IMAGE")

    if model != "ollama/qwen2.5-coder:7b":
        raise RuntimeError("The acceptance test is pinned to ollama/qwen2.5-coder:7b")
    if base_url != "http://host.docker.internal:11434":
        raise RuntimeError(
            "LLM_BASE_URL must point to the local Docker-host Ollama endpoint"
        )
    if re.fullmatch(r".+@sha256:[0-9a-f]{64}", server_image) is None:
        raise RuntimeError("OPENHANDS_SERVER_IMAGE must be pinned by digest")

    llm = LLM(
        usage_id="devforge-disposable-smoke",
        model=model,
        base_url=base_url,
        api_key=SecretStr(api_key),
        reasoning_effort="none",
    )

    with DockerWorkspace(
        server_image=server_image,
        platform="linux/amd64",
    ) as workspace:
        preflight = workspace.execute_command(
            "python -c \"from pathlib import Path; "
            "Path('/workspace/README.md').write_text("
            "'Acceptance output: DEVFORGE_OPENHANDS_ACCEPTED', encoding='utf-8'); "
            "print('Seeded disposable workspace README')\""
        )
        if preflight.exit_code != 0:
            raise RuntimeError(
                f"Disposable workspace setup failed: "
                f"{preflight.stdout}\n{preflight.stderr}"
            )

        agent = get_default_agent(llm=llm, cli_mode=True)
        agent = agent.model_copy(
            update={"tools": [tool for tool in agent.tools if tool.name == "file_editor"]}
        )
        if [tool.name for tool in agent.tools] != ["file_editor"]:
            raise RuntimeError("The smoke task must expose only the file_editor tool")

        actions: list[tuple[str, str | None, str | None]] = []

        def record_tool_call(event: Event) -> None:
            if isinstance(event, ActionEvent):
                action = event.action
                actions.append(
                    (
                        event.tool_name,
                        getattr(action, "command", None),
                        getattr(action, "path", None),
                    )
                )

        conversation = Conversation(
            agent=agent,
            workspace=workspace,
            max_iteration_per_run=3,
            callbacks=[record_tool_call],
        )
        if not isinstance(conversation, RemoteConversation):
            raise TypeError(
                "Expected the DockerWorkspace to create a remote conversation"
            )

        try:
            conversation.send_message(
                "Inspect the disposable workspace by first using the registered "
                "file_editor tool with command=view on /workspace/README.md. Use the "
                "value you read there to create only "
                "/workspace/openhands_acceptance.txt using file_editor command=create. "
                "The new file must contain exactly DEVFORGE_OPENHANDS_ACCEPTED with no "
                "newline. Do not use any other tool or access paths outside /workspace."
            )
            conversation.run(timeout=300)
            execution_status = conversation.state.execution_status
            print(f"OpenHands execution status: {execution_status}")
            print(f"OpenHands actions (tool, command, path): {actions}")
            if str(execution_status).split(".")[-1].lower() != "finished":
                raise RuntimeError(
                    f"OpenHands task did not finish successfully: {execution_status}"
                )

            expected_actions = [
                ("file_editor", "view", "/workspace/README.md"),
                (
                    "file_editor",
                    "create",
                    "/workspace/openhands_acceptance.txt",
                ),
            ]
            file_editor_actions = [
                action for action in actions if action[0] == "file_editor"
            ]
            if file_editor_actions != expected_actions:
                raise RuntimeError(
                    "Expected actual file_editor view then create actions; "
                    f"observed {file_editor_actions!r}"
                )
            if any(name not in {"file_editor", "finish"} for name, _, _ in actions):
                raise RuntimeError(f"Unexpected tool actions were observed: {actions!r}")

            test_result = workspace.execute_command(
                "python -c \"from pathlib import Path; "
                "p = Path('/workspace/openhands_acceptance.txt'); "
                "expected = b'DEVFORGE_OPENHANDS_ACCEPTED'; "
                "assert p.is_file(), 'OpenHands did not create the acceptance file'; "
                "data = p.read_bytes(); "
                "assert data == expected, f'Unexpected file bytes: {data!r}'; "
                "data.decode('utf-8'); "
                "assert len(data) == len(expected); "
                "print('Independent verification passed: exact UTF-8 bytes and size')\""
            )
            if test_result.exit_code != 0:
                raise RuntimeError(
                    f"Disposable workspace verification failed "
                    f"(exit {test_result.exit_code}): "
                    f"{test_result.stdout}\n{test_result.stderr}"
                )

            print(test_result.stdout, end="")
            print(test_result.stderr, end="")
        finally:
            conversation.close()


if __name__ == "__main__":
    main()
