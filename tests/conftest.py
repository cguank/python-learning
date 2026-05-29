from pathlib import Path
import os
import tempfile

import pytest
from fastapi.testclient import TestClient

_test_root = tempfile.TemporaryDirectory()
_test_dir = Path(_test_root.name)

os.environ["DATABASE_URL"] = f"sqlite:///{_test_dir / 'test.db'}"
os.environ["UPLOAD_DIR"] = str(_test_dir / "uploads")
os.environ["JWT_SECRET_KEY"] = "test-secret-at-least-32-bytes-long"
os.environ["REDIS_URL"] = "memory://"
os.environ["REFRESH_TOKEN_COOKIE_SECURE"] = "false"
os.environ["REFRESH_TOKEN_COOKIE_SAMESITE"] = "lax"

from app.db.session import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.token_sessions import get_token_session_store  # noqa: E402


@pytest.fixture(autouse=True)
def reset_database() -> None:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    Path(os.environ["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    store = get_token_session_store()
    clear = getattr(store, "clear", None)
    if clear is not None:
        clear()


@pytest.fixture()
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def token_headers(client: TestClient) -> dict[str, str]:
    register_response = client.post(
        "/auth/register",
        json={"email": "alice@example.com", "password": "password123"},
    )
    assert register_response.status_code == 201
    login_response = client.post(
        "/auth/login",
        data={"username": "alice@example.com", "password": "password123"},
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
