from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient

from devforge_api.config import Settings
from devforge_api.main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TemporaryDirectory(prefix="devforge-test-") as directory:
        root = Path(directory)
        settings = Settings(
            data_dir=root / "data",
            cors_origins=("http://localhost:5173",),
            auth_password="test-only-secret-" + "x" * 32,
        )
        with TestClient(
            create_app(settings=settings),
            headers={"Origin": "http://localhost:5173"},
        ) as test_client:
            login = test_client.post(
                "/api/v1/auth/login",
                json={"password": settings.auth_password},
            )
            assert login.status_code == 200
            yield test_client
