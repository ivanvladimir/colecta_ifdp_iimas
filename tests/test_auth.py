"""Logout revokes both tokens: copies of them stop working too."""

from fastapi.testclient import TestClient
from sqlalchemy import update

from colecta.asgi import create_app
from colecta.core.db.database_sync import get_db_ctx
from colecta.models import User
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
    # Profile badge renders a Spanish role label, not raw Python UserRole.* repr
    prof = client.post("/api/v1/profile", headers=bearer).text
    assert "Grabador(a)" in prof and "UserRole." not in prof


def test_deleted_user_cannot_refresh_token():
    with get_db_ctx() as session:
        _add_user(
            session,
            UserCreate(
                name="Del", username="tdelref", email="tdelref@ej.com", password=PASSWORD
            ),
            UserRole.user,
        )
    client = TestClient(create_app())
    r = client.post(
        "/api/v1/auth/login/json", json={"username": "tdelref", "password": PASSWORD}
    )
    assert r.status_code == 200
    assert client.post("/api/v1/auth/refresh").status_code == 200

    with get_db_ctx() as session:
        session.execute(
            update(User).where(User.username == "tdelref").values(is_deleted=True)
        )

    r_ref = client.post("/api/v1/auth/refresh")
    assert r_ref.status_code == 401
    assert "refresh_token=" in r_ref.headers.get("set-cookie", "")


def test_long_password_trimmed_username_and_health_without_lifespan():
    import pytest
    from pydantic import ValidationError

    with get_db_ctx() as session:
        _add_user(
            session,
            UserCreate(
                name="Trim", username="ttrim", email="ttrim@ej.com", password=PASSWORD
            ),
            UserRole.user,
        )

    with pytest.raises(ValidationError):
        UserCreate(
            name="Long",
            username="tlong",
            email="tlong@ej.com",
            password="Aa1!" + "x" * 70,
        )

    client = TestClient(create_app())
    # >72-byte password fails with 401 instead of crashing bcrypt with 500
    r_long = client.post(
        "/api/v1/auth/login/json",
        json={"username": "ttrim", "password": "Aa1!" + "x" * 80},
    )
    assert r_long.status_code == 401

    # Leading/trailing whitespace around username (e.g. phone keyboard) still logs in
    r_trim = client.post(
        "/api/v1/auth/login/json",
        json={"username": " ttrim ", "password": PASSWORD},
    )
    assert r_trim.status_code == 200

    # /health works even without lifespan and matches schema types
    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert r_health.json()["version"] == "0.1.0"
    assert isinstance(r_health.json()["uptime_worker"], float)
