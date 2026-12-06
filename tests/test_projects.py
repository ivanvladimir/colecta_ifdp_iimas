"""End to end: a manager sets up a project, a user records, a reviewer reviews."""

from fastapi.testclient import TestClient
from sqlalchemy import select

from colecta.asgi import create_app
from colecta.core.db.database_sync import get_db_ctx
from colecta.models import Project, ProjectText, Recording
from colecta.schemas.user import UserCreate, UserRole
from colecta.utils.user import _add_user

PASSWORD = "Str1ngst!"
client = TestClient(create_app())


def _user(username, role):
    with get_db_ctx() as session:
        _add_user(
            session,
            UserCreate(
                name=username,
                username=username,
                email=f"{username}@ej.com",
                password=PASSWORD,
            ),
            role,
        )
    r = client.post(
        "/api/v1/auth/login/json", json={"username": username, "password": PASSWORD}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _rec():
    with get_db_ctx() as s:
        r = s.scalars(select(Recording)).one()
        return r.id, r.status.value, r.review_comment, r.path


def _version():
    """What the review form sends: changes when the audio is replaced."""
    with get_db_ctx() as s:
        return str(s.scalars(select(Recording.updated_at)).one())


def test_project_flow():
    pm = _user("tpm", UserRole.project_manager)
    rec_user = _user("trec", UserRole.user)
    reviewer = _user("trev", UserRole.reviewer)
    outsider = _user("tout", UserRole.user)

    # Only managers create projects
    assert (
        client.post(
            "/api/v1/projects/create", data={"name": "X"}, headers=rec_user
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/projects/create", data={"name": "Voces"}, headers=pm
        ).status_code
        == 200
    )
    with get_db_ctx() as s:
        pid = s.scalars(select(Project.id).where(Project.name == "Voces")).one()
    base = f"/api/v1/projects/{pid}"

    # Texts: a .txt twice (second time all skipped), then a paste
    for _ in range(2):
        r = client.post(
            f"{base}/texts",
            data={"kind": "txt"},
            files={"file": ("frases.txt", b"uno\ndos\n", "text/plain")},
            headers=pm,
        )
        assert r.status_code == 200
    assert "Se omitieron 2" in r.text
    client.post(f"{base}/texts", data={"kind": "paste", "pasted": "tres"}, headers=pm)
    with get_db_ctx() as s:
        keys = s.scalars(
            select(ProjectText.key)
            .where(ProjectText.project_id == pid)
            .order_by(ProjectText.position)
        ).all()
        text_id = s.scalars(
            select(ProjectText.id).where(ProjectText.key == "frases_0001")
        ).one()
    assert keys[:2] == ["frases_0001", "frases_0002"] and len(keys) == 3

    for name in ("trec", "trev"):
        client.post(f"{base}/members", data={"username": name}, headers=pm)
    assert client.post(base, headers=outsider).status_code == 403

    # The user records; bad formats are refused
    upload = f"{base}/texts/{text_id}/recording"
    bad = client.post(
        upload, files={"audio": ("a", b"x", "text/plain")}, headers=rec_user
    )
    assert bad.status_code == 400
    # Generic content type: the format comes from the bytes (WebM magic)
    sniffed = client.post(
        upload,
        files={"audio": ("a", b"\x1a\x45\xdf\xa3v0", "application/octet-stream")},
        headers=rec_user,
    )
    assert sniffed.status_code == 200, sniffed.text
    assert (
        client.post(
            upload,
            files={"audio": ("a", b"v1", "audio/webm;codecs=opus")},
            headers=rec_user,
        ).status_code
        == 200
    )
    assert (
        client.post(
            upload, files={"audio": ("a", b"v1", "audio/webm")}, headers=reviewer
        ).status_code
        == 403
    )
    rec_id = _rec()[0]

    audio = f"/api/v1/projects/recordings/{rec_id}/audio"
    assert client.get(audio, headers=outsider).status_code == 403
    r = client.get(audio, headers=reviewer)
    assert r.content == b"v1" and r.headers["cache-control"] == "private, no-store"

    # Reject -> user re-records -> back to pending, review cleared
    review = f"/api/v1/projects/recordings/{rec_id}/review"
    assert (
        client.post(
            review,
            data={"decision": "rejected", "version": _version()},
            headers=rec_user,
        ).status_code
        == 403
    )
    client.post(
        review,
        data={"decision": "rejected", "comment": "ruido", "version": _version()},
        headers=reviewer,
    )
    assert (
        "ruido" in client.post(base, headers=rec_user).text
    )  # comment reaches the user
    seen = _version()  # the reviewer loads the page with v1...
    client.post(upload, files={"audio": ("a", b"v2", "audio/ogg")}, headers=rec_user)
    _, status, comment, path = _rec()
    assert (status, comment, path.endswith(".ogg")) == ("pending", None, True)
    assert client.get(audio, headers=pm).content == b"v2"
    from colecta.core.config import settings

    assert [f.name for f in (settings.RECORDINGS_DIR_PATH / str(pid)).iterdir()] == [
        path.split("/")[1]
    ]  # old .webm gone

    # ...and can't approve v2 with the form loaded for v1
    r = client.post(
        review, data={"decision": "approved", "version": seen}, headers=reviewer
    )
    assert "La grabación cambió" in r.text and _rec()[1] == "pending"

    # Approved is final
    client.post(
        review, data={"decision": "approved", "version": _version()}, headers=reviewer
    )
    assert _rec()[1] == "approved"
    assert (
        client.post(
            upload, files={"audio": ("a", b"v3", "audio/ogg")}, headers=rec_user
        ).status_code
        == 400
    )

    for page in ("/projects", f"/projects/{pid}"):
        assert client.get(page).status_code == 200
