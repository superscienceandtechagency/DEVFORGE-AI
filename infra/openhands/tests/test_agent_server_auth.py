from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

config_module = pytest.importorskip("openhands.agent_server.config")
dependencies_module = pytest.importorskip("openhands.agent_server.dependencies")

from infra.openhands.worker import _ensure_agent_server_api_key


def test_generated_agent_server_key_rejects_unauthenticated_requests(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with patch.dict(
        os.environ,
        {"OH_SESSION_API_KEYS_0": "", "SESSION_API_KEY": ""},
        clear=True,
    ):
        key = _ensure_agent_server_api_key()
        config = config_module.load_config(config_path=tmp_path / "missing.json")

    assert config.session_api_keys == [key]
    app = FastAPI()
    app.state.config = config

    @app.get("/api/protected", dependencies=[Depends(dependencies_module.check_session_api_key)])
    def protected_route() -> dict[str, bool]:
        return {"ok": True}

    client = TestClient(app)
    assert client.get("/api/protected").status_code == 401
    assert (
        client.get(
            "/api/protected",
            headers={"X-Session-API-Key": "not-the-session-key"},
        ).status_code
        == 401
    )
    authorized = client.get(
        "/api/protected",
        headers={"X-Session-API-Key": key},
    )
    assert authorized.status_code == 200
    assert key not in authorized.text
    assert key not in caplog.text
