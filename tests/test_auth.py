"""Logout revokes both tokens: copies of them stop working too."""

from fastapi.testclient import TestClient

from colecta.asgi import create_app
from colecta.core.db.database_sync import get_db_ctx
from colecta.schemas.user import UserCreate, UserRole
from colecta.utils.user import _add_user

PASSWORD = "Str1ngst!"


def test_logout_revokes_access_and_refresh_tokens():
    with get_db_ctx() as session:
        _add_user(
            session,
            UserCreate(
                name="tauth", username="tauth", email="tauth@ej.com", password=PASSWORD
            ),
            UserRole.user,
        )
    client = TestClient(create_app())
    r = client.post(
        "/api/v1/auth/login/json", json={"username": "tauth", "password": PASSWORD}
    )
    assert r.status_code == 200, r.text
    bearer = {"Authorization": f"Bearer {r.json()['access_token']}"}
    refresh = client.cookies["refresh_token"]

    assert client.get("/api/v1/auth/me", headers=bearer).status_code == 200
    assert client.post("/api/v1/auth/refresh").status_code == 200

    assert client.post("/api/v1/auth/logout", headers=bearer).status_code == 200
    assert client.get("/api/v1/auth/me", headers=bearer).status_code == 401
    client.cookies.set("refresh_token", refresh)  # a copy of the old cookie
    assert client.post("/api/v1/auth/refresh").status_code == 401
