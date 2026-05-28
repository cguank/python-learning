from datetime import timedelta

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import create_refresh_token, generate_token_id
from app.db.session import SessionLocal
from app.repositories.users import UserRepository


def register_and_login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/auth/register",
        json={"email": email, "password": "password123"},
    )
    assert response.status_code == 201

    response = client.post(
        "/auth/login",
        data={"username": email, "password": "password123"},
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"
    token = response.json()
    assert "refresh_token" not in token
    assert response.cookies[settings.refresh_token_cookie_name]
    return {"Authorization": f"Bearer {token['access_token']}"}


def test_register_login_and_me(client: TestClient) -> None:
    headers = register_and_login(client, "me@example.com")

    response = client.get("/auth/me", headers=headers)

    assert response.status_code == 200
    assert response.json()["email"] == "me@example.com"


def test_refresh_token_flow(client: TestClient) -> None:
    response = client.post(
        "/auth/register",
        json={"email": "refresh@example.com", "password": "password123"},
    )
    assert response.status_code == 201

    response = client.post(
        "/auth/login",
        data={"username": "refresh@example.com", "password": "password123"},
    )
    assert response.status_code == 200
    login_token = response.json()
    assert "refresh_token" not in login_token
    assert response.cookies[settings.refresh_token_cookie_name]

    response = client.post("/auth/refresh")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"
    assert response.cookies[settings.refresh_token_cookie_name]
    refreshed_token = response.json()
    assert refreshed_token["access_token"]
    assert "refresh_token" not in refreshed_token

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {refreshed_token['access_token']}"},
    )
    assert response.status_code == 200
    assert response.json()["email"] == "refresh@example.com"

    client.cookies.set(settings.refresh_token_cookie_name, login_token["access_token"])
    response = client.post("/auth/refresh")
    assert response.status_code == 401


def test_expired_refresh_token_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/auth/register",
        json={"email": "expired-refresh@example.com", "password": "password123"},
    )
    assert response.status_code == 201

    expired_refresh_token = create_refresh_token(
        subject=str(response.json()["id"]),
        sid=generate_token_id(),
        jti=generate_token_id(),
        expires_delta=timedelta(seconds=-1),
    )
    client.cookies.set(settings.refresh_token_cookie_name, expired_refresh_token)

    response = client.post("/auth/refresh")

    assert response.status_code == 401


def test_new_login_kicks_previous_session_immediately(client: TestClient) -> None:
    response = client.post(
        "/auth/register",
        json={"email": "single-login@example.com", "password": "password123"},
    )
    assert response.status_code == 201

    response = client.post(
        "/auth/login",
        data={"username": "single-login@example.com", "password": "password123"},
    )
    assert response.status_code == 200
    old_access_token = response.json()["access_token"]
    old_refresh_token = response.cookies[settings.refresh_token_cookie_name]

    response = client.post(
        "/auth/login",
        data={"username": "single-login@example.com", "password": "password123"},
    )
    assert response.status_code == 200
    new_access_token = response.json()["access_token"]

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {old_access_token}"},
    )
    assert response.status_code == 401

    client.cookies.set(settings.refresh_token_cookie_name, old_refresh_token)
    response = client.post("/auth/refresh")
    assert response.status_code == 401

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {new_access_token}"},
    )
    assert response.status_code == 200


def test_refresh_token_replay_revokes_session(client: TestClient) -> None:
    response = client.post(
        "/auth/register",
        json={"email": "replay@example.com", "password": "password123"},
    )
    assert response.status_code == 201

    response = client.post(
        "/auth/login",
        data={"username": "replay@example.com", "password": "password123"},
    )
    assert response.status_code == 200
    old_refresh_token = response.cookies[settings.refresh_token_cookie_name]

    response = client.post("/auth/refresh")
    assert response.status_code == 200
    refreshed_access_token = response.json()["access_token"]

    client.cookies.set(settings.refresh_token_cookie_name, old_refresh_token)
    response = client.post("/auth/refresh")
    assert response.status_code == 401

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {refreshed_access_token}"},
    )
    assert response.status_code == 401


def test_admin_can_kick_user_session_immediately(client: TestClient) -> None:
    response = client.post(
        "/auth/register",
        json={"email": "admin@example.com", "password": "password123"},
    )
    assert response.status_code == 201

    with SessionLocal() as db:
        admin = UserRepository(db).get_by_email("admin@example.com")
        assert admin is not None
        admin.is_admin = True
        db.commit()

    response = client.post(
        "/auth/register",
        json={"email": "kick-me@example.com", "password": "password123"},
    )
    assert response.status_code == 201
    target_user_id = response.json()["id"]

    response = client.post(
        "/auth/login",
        data={"username": "kick-me@example.com", "password": "password123"},
    )
    assert response.status_code == 200
    target_access_token = response.json()["access_token"]
    target_refresh_token = response.cookies[settings.refresh_token_cookie_name]

    response = client.post(
        "/auth/login",
        data={"username": "admin@example.com", "password": "password123"},
    )
    assert response.status_code == 200
    admin_access_token = response.json()["access_token"]

    response = client.post(
        f"/auth/users/{target_user_id}/kick",
        headers={"Authorization": f"Bearer {admin_access_token}"},
    )
    assert response.status_code == 204

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {target_access_token}"},
    )
    assert response.status_code == 401

    client.cookies.set(settings.refresh_token_cookie_name, target_refresh_token)
    response = client.post("/auth/refresh")
    assert response.status_code == 401


def test_task_crud_search_and_permissions(client: TestClient) -> None:
    alice_headers = register_and_login(client, "alice@example.com")
    bob_headers = register_and_login(client, "bob@example.com")

    response = client.post(
        "/tasks",
        headers=alice_headers,
        json={
            "title": "Learn FastAPI",
            "description": "Build task CRUD with SQLAlchemy",
            "priority": 2,
        },
    )
    assert response.status_code == 201
    task_id = response.json()["id"]

    response = client.get(f"/tasks/{task_id}", headers=bob_headers)
    assert response.status_code == 404

    response = client.patch(
        f"/tasks/{task_id}",
        headers=alice_headers,
        json={"status": "done", "priority": 1},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "done"
    assert response.json()["priority"] == 1

    response = client.get("/tasks?q=sqlalchemy&page=1&size=10", headers=alice_headers)
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["id"] == task_id

    response = client.get("/tasks", headers=bob_headers)
    assert response.status_code == 200
    assert response.json()["total"] == 0


def test_attachment_upload_download_and_delete(
    client: TestClient,
    token_headers: dict[str, str],
) -> None:
    response = client.post(
        "/tasks",
        headers=token_headers,
        json={"title": "Task with file", "description": "Upload a note"},
    )
    assert response.status_code == 201
    task_id = response.json()["id"]

    response = client.post(
        f"/tasks/{task_id}/attachments",
        headers=token_headers,
        files={"file": ("note.txt", b"hello attachment", "text/plain")},
    )
    assert response.status_code == 201
    attachment_id = response.json()["id"]
    assert response.json()["filename"] == "note.txt"
    assert response.json()["size"] == len(b"hello attachment")

    response = client.get(f"/tasks/{task_id}/attachments", headers=token_headers)
    assert response.status_code == 200
    assert len(response.json()) == 1

    response = client.get(
        f"/tasks/{task_id}/attachments/{attachment_id}/download",
        headers=token_headers,
    )
    assert response.status_code == 200
    assert response.content == b"hello attachment"

    response = client.delete(
        f"/tasks/{task_id}/attachments/{attachment_id}",
        headers=token_headers,
    )
    assert response.status_code == 204

    response = client.get(f"/tasks/{task_id}/attachments", headers=token_headers)
    assert response.status_code == 200
    assert response.json() == []
