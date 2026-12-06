from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    cors_origins: tuple[str, ...]
    auth_password: str = ""
    auth_session_ttl_seconds: int = 28_800
    auth_cookie_secure: bool = False
    task_submission_limit: int = 10
    task_submission_window_seconds: int = 3600
    max_request_body_bytes: int = 1_048_576

    @classmethod
    def from_environment(cls) -> Settings:
        data_dir = Path(os.environ.get("DEVFORGE_DATA_DIR", "./data")).expanduser().resolve()
        origins = os.environ.get(
            "DEVFORGE_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        )
        try:
            session_ttl = int(os.environ.get("DEVFORGE_SESSION_TTL_SECONDS", "28800"))
        except ValueError as error:
            raise RuntimeError("DEVFORGE_SESSION_TTL_SECONDS must be an integer") from error
        try:
            submission_limit = int(os.environ.get("DEVFORGE_TASK_SUBMISSION_LIMIT", "10"))
            submission_window = int(
                os.environ.get("DEVFORGE_TASK_SUBMISSION_WINDOW_SECONDS", "3600")
            )
            max_request_body = int(
                os.environ.get("DEVFORGE_MAX_REQUEST_BODY_BYTES", "1048576")
            )
        except ValueError as error:
            raise RuntimeError("Task submission rate-limit settings must be integers") from error
        if submission_limit < 1 or submission_limit > 1000:
            raise RuntimeError("DEVFORGE_TASK_SUBMISSION_LIMIT must be between 1 and 1000")
        if submission_window < 1 or submission_window > 604800:
            raise RuntimeError(
                "DEVFORGE_TASK_SUBMISSION_WINDOW_SECONDS must be between 1 and 604800"
            )
        if max_request_body < 1024 or max_request_body > 16_777_216:
            raise RuntimeError(
                "DEVFORGE_MAX_REQUEST_BODY_BYTES must be between 1024 and 16777216"
            )
        return cls(
            data_dir=data_dir,
            cors_origins=tuple(origin.strip() for origin in origins.split(",") if origin.strip()),
            auth_password=os.environ.get("DEVFORGE_AUTH_PASSWORD", ""),
            auth_session_ttl_seconds=session_ttl,
            auth_cookie_secure=os.environ.get("DEVFORGE_AUTH_COOKIE_SECURE", "false").lower()
            in {"1", "true", "yes"},
            task_submission_limit=submission_limit,
            task_submission_window_seconds=submission_window,
            max_request_body_bytes=max_request_body,
        )

    @property
    def database_path(self) -> Path:
        return self.data_dir / "devforge.sqlite3"

    @property
    def workspaces_dir(self) -> Path:
        return self.data_dir / "workspaces"
