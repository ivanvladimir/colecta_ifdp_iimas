"""Admin panel: login, role check, user creation/editing and field validation."""

import re

from fastapi.testclient import TestClient
from sqlalchemy import select

from colecta.asgi import create_app
from colecta.core.db.database_sync import get_db_ctx
from colecta.core.security import verify_password
from colecta.models import User
from colecta.schemas.user import UserCreate, UserRole
from colecta.utils.user import _add_user

PASSWORD = "Str1ngst!"


def _csrf(html: str) -> str:
    m = re.search(r'name="csrftoken"[^>]*value="([^"]+)"', html) or re.search(
        r'value="([^"]+)"[^>]*name="csrftoken"', html
    )
    assert m, "CSRF token not found in form"
    return m.group(1)


def test_admin_login_create_edit_and_validation():
    with get_db_ctx() as session:
        _add_user(
            session,
            UserCreate(
                name="Admin", username="tadmin", email="tadmin@ej.com", password=PASSWORD
            ),
            UserRole.admin,
        )
        _add_user(
            session,
            UserCreate(
                name="Normal",
                username="tnormal",
                email="tnormal@ej.com",
                password=PASSWORD,
            ),
            UserRole.user,
        )

    client = TestClient(create_app())

    # Non-admin cannot log into /admin
    csrf = _csrf(client.get("/admin/login").text)
    r = client.post(
        "/admin/login",
        data={"username": "tnormal", "password": PASSWORD, "csrftoken": csrf},
        follow_redirects=False,
    )
    assert r.status_code == 400

    # Admin logs in
    csrf = _csrf(client.get("/admin/login").text)
    r = client.post(
        "/admin/login",
        data={"username": "tadmin", "password": PASSWORD, "csrftoken": csrf},
        follow_redirects=False,
    )
    assert r.status_code == 303

    # Username with '@' (which would break login) and weak password are rejected
    csrf = _csrf(client.get("/admin/user/create").text)
    r = client.post(
        "/admin/user/create",
        data={
            "csrftoken": csrf,
            "name": "Malo",
            "username": "bad@name",
            "email": "bad@ej.com",
            "password": "weak",
            "role": "user",
        },
        follow_redirects=False,
    )
    assert r.status_code == 422

    # Valid user creation trims whitespace, hashes password and stores user
    csrf = _csrf(client.get("/admin/user/create").text)
    r = client.post(
        "/admin/user/create",
        data={
            "csrftoken": csrf,
            "name": "  Creada  ",
            "username": " tcreada ",
            "email": " tcreada@ej.com ",
            "password": PASSWORD,
            "role": "user",
            "is_verified": "on",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    with get_db_ctx() as session:
        created = session.scalars(select(User).where(User.username == "tcreada")).one()
        assert created.name == "Creada" and created.email == "tcreada@ej.com"
        assert verify_password(PASSWORD, created.hashed_password)
        created_id = created.id

    # Duplicate username/email and >72-byte password return 422, not 500
    csrf = _csrf(client.get("/admin/user/create").text)
    r_dup = client.post(
        "/admin/user/create",
        data={
            "csrftoken": csrf,
            "name": "Dup",
            "username": "tcreada",
            "email": "tcreada@ej.com",
            "password": PASSWORD,
            "role": "user",
        },
        follow_redirects=False,
    )
    assert r_dup.status_code == 422
    csrf = _csrf(client.get("/admin/user/create").text)
    r_long = client.post(
        "/admin/user/create",
        data={
            "csrftoken": csrf,
            "name": "Long",
            "username": "tlongadm",
            "email": "tlongadm@ej.com",
            "password": "Aa1!" + "x" * 80,
            "role": "user",
        },
        follow_redirects=False,
    )
    assert r_long.status_code == 422

    # Edit without password keeps existing hash; hard delete is disabled
    edit_url = f"/admin/user/edit?pk={created_id}"
    r_get = client.get(edit_url)
    assert r_get.status_code == 200
    csrf = _csrf(r_get.text)
    r = client.post(
        edit_url,
        data={
            "csrftoken": csrf,
            "name": "Creada Editada",
            "username": "tcreada",
            "email": "tcreada@ej.com",
            "password": "",
            "role": "reviewer",
            "is_verified": "on",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    with get_db_ctx() as session:
        edited = session.get(User, created_id)
        assert edited is not None
        assert edited.name == "Creada Editada"
        assert edited.role == UserRole.reviewer
        assert verify_password(PASSWORD, edited.hashed_password)

    # Detail page loads with can_delete=False and delete action is rejected
    r_detail = client.get(f"/admin/user/detail?pk={created_id}")
    assert r_detail.status_code == 200
    r_del = client.post(
        f"/admin/_api/user/action?name=delete&pks={created_id}",
        headers={"X-CSRFToken": _csrf(r_detail.text)},
    )
    assert r_del.status_code in (400, 403)
    with get_db_ctx() as session:
        assert session.get(User, created_id) is not None
