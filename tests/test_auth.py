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


def test_profile_update_and_taken_email():
    for name in ("tprof", "tprof2"):
        with get_db_ctx() as session:
            _add_user(
                session,
                UserCreate(
                    name=name, username=name, email=f"{name}@ej.com", password=PASSWORD
                ),
                UserRole.user,
            )
    client = TestClient(create_app())
    token = client.post(
        "/api/v1/auth/login/json", json={"username": "tprof", "password": PASSWORD}
    ).json()["access_token"]
    bearer = {"Authorization": f"Bearer {token}"}

    def update(email):
        return client.post(
            "/api/v1/profile/update",
            data={"name": "Nuevo Nombre", "email": email},
            headers=bearer,
        )

    r = update("tprof2@ej.com")
    assert "Ese correo ya está en uso" in r.text
    r = update("nuevo@ej.com")
    assert r.status_code == 200 and "Nuevo Nombre" in r.text
    me = client.get("/api/v1/auth/me", headers=bearer).json()
    assert (me["name"], me["email"]) == ("Nuevo Nombre", "nuevo@ej.com")
