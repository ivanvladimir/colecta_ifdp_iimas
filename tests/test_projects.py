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

    # Texts: first a preview (nothing added), then confirmed from the preview's raw
    r = client.post(
        f"{base}/texts",
        data={"kind": "txt"},
        files={"file": ("frases.txt", b"uno\ndos\n", "text/plain")},
        headers=pm,
    )
    assert "¿Agregar 2 textos?" in r.text
    with get_db_ctx() as s:
        assert not s.scalars(select(ProjectText)).all()
    confirm = {
        "kind": "txt",
        "filename": "frases.txt",
        "raw": "uno\ndos\n",
        "confirm": "1",
    }
    for _ in range(2):  # second time all skipped
        r = client.post(f"{base}/texts", data=confirm, headers=pm)
        assert r.status_code == 200
    assert "Se omitieron 2" in r.text
    client.post(
        f"{base}/texts",
        data={"kind": "paste", "pasted": "tres", "confirm": "1"},
        headers=pm,
    )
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

    # Several members in one go; a manager can't be added
    r = client.post(
        f"{base}/members", data={"username": ["trec", "trev", "tpm"]}, headers=pm
    )
    assert "Se agregó a: trec, trev." in r.text and "no es grabador(a)" in r.text
    assert client.post(base, headers=outsider).status_code == 403

    # No recording until the user confirms age and agrees, both boxes required
    upload = f"{base}/texts/{text_id}/recording"
    assert "18 años o más" in client.post(base, headers=rec_user).text
    assert (
        client.post(upload, files={"audio": ("a", b"v0", "audio/webm")}, headers=rec_user).status_code
        == 403
    )
    consent = f"{base}/consent"
    half = client.post(consent, data={"adult": "true"}, headers=rec_user).text
    # The missing box is named next to it; the ticked one stays ticked
    assert 'id="agree-err"' in half and 'id="adult-err"' not in half
    assert half.count("checked") == 1
    assert client.post(consent, data={"adult": "true", "agree": "true"}, headers=rec_user).status_code == 200
    assert "18 años o más" not in client.post(base, headers=rec_user).text

    # The user records; bad formats are refused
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
    r_up = client.post(
        upload,
        files={"audio": ("a", b"v1", "audio/webm;codecs=opus")},
        data={"transcription": "  uno, pues  "},
        headers=rec_user,
    )
    assert r_up.status_code == 200
    up_body = r_up.json()
    assert up_body["audio_url"] and up_body["delete_url"]
    # The re-take carries the recorder's own version of the prompt, trimmed
    with get_db_ctx() as s:
        assert s.scalars(select(Recording.transcription)).one() == "uno, pues"
    assert "uno, pues" in client.post(base, headers=rec_user).text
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
    # A rejection needs a reason, so the user knows what to change
    r = client.post(
        review, data={"decision": "rejected", "version": _version()}, headers=reviewer
    )
    assert "elige o escribe el motivo" in r.text and _rec()[1] == "pending"
    r = client.post(
        review,
        data={"decision": "rejected", "reason": "Se corta", "version": _version()},
        headers=reviewer,
    )
    assert "review-done" in r.headers["hx-trigger"] and _rec()[1] == "rejected"
    # Undo puts it back in the queue
    undo = f"/api/v1/projects/recordings/{rec_id}/undo"
    assert "Decisión deshecha" in client.post(undo, headers=reviewer).text
    assert _rec()[1:3] == ("pending", None)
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
    # Nothing to undo on a take that was recorded again
    assert "Ya no se puede deshacer" in client.post(undo, headers=reviewer).text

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

    # The recorder can delete their own takes (the approved one is deleted at the end)
    with get_db_ctx() as s:
        dos = s.scalars(select(ProjectText.id).where(ProjectText.content == "dos")).one()
    client.post(
        f"{base}/texts/{dos}/recording",
        files={"audio": ("a", b"v1", "audio/webm")},
        headers=rec_user,
    )
    with get_db_ctx() as s:
        dos_id, dos_path = s.execute(
            select(Recording.id, Recording.path).where(Recording.text_id == dos)
        ).one()
    delete = f"/api/v1/projects/recordings/{dos_id}/delete"
    assert client.post(delete, headers=reviewer).status_code == 404  # not theirs
    assert client.post(delete, headers=rec_user).status_code == 200
    assert not (settings.RECORDINGS_DIR_PATH / dos_path).exists()
    assert _rec()[0] == rec_id  # only the approved take is left

    # Texts nobody recorded can be deleted; recorded ones can't
    with get_db_ctx() as s:
        tres = s.scalars(
            select(ProjectText.id).where(ProjectText.content == "tres")
        ).one()
    assert "Se borró" in client.post(f"{base}/texts/{tres}/delete", headers=pm).text
    assert (
        "ya lo grabó" in client.post(f"{base}/texts/{text_id}/delete", headers=pm).text
    )

    # Language: a code or nothing
    assert (
        "debe ser un código"
        in client.post(
            f"{base}/language", data={"language": "náhuatl"}, headers=pm
        ).text
    )
    client.post(f"{base}/language", data={"language": "nah"}, headers=pm)
    assert 'lang="nah"' in client.post(base, headers=rec_user).text

    # Contact: recognized shapes become links, anything else stays plain text
    client.post(f"{base}/contact", data={"contact": "coord@example.mx"}, headers=pm)
    assert 'href="mailto:coord@example.mx"' in client.post(base, headers=rec_user).text
    client.post(f"{base}/contact", data={"contact": "+52 55 1234 5678"}, headers=pm)
    assert 'href="tel:+525512345678"' in client.post(base, headers=rec_user).text
    client.post(f"{base}/contact", data={"contact": "javascript:alert(1)"}, headers=pm)
    page = client.post(base, headers=rec_user).text
    assert "javascript:alert(1)" in page and 'href="javascript' not in page
    assert client.post(f"{base}/contact", data={"contact": "x"}, headers=rec_user).status_code == 403

    # The list says where each person stands
    assert "Grabaste 1 de 2" in client.post("/api/v1/projects", headers=rec_user).text

    # Home: each role's next step
    assert "Sigue grabando" in client.post("/api/v1/home", headers=rec_user).text
    assert "Estás al día" in client.post("/api/v1/home", headers=reviewer).text
    assert "Crear proyecto" in client.post("/api/v1/home", headers=pm).text

    # Approved takes too: it is their voice
    assert (
        client.post(
            f"/api/v1/projects/recordings/{rec_id}/delete", headers=rec_user
        ).status_code
        == 200
    )
    with get_db_ctx() as s:
        assert s.scalars(select(Recording)).all() == []

    for page in ("/projects", f"/projects/{pid}"):
        assert client.get(page).status_code == 200


def test_large_text_confirm_paste_after_delete_and_review_race():
    pm = _user("tpm2", UserRole.project_manager)
    rec_user = _user("trec2", UserRole.user)
    rev1 = _user("trev2a", UserRole.reviewer)
    rev2 = _user("trev2b", UserRole.reviewer)

    assert (
        client.post(
            "/api/v1/projects/create", data={"name": "EdgeCases"}, headers=pm
        ).status_code
        == 200
    )
    with get_db_ctx() as s:
        pid = s.scalars(select(Project.id).where(Project.name == "EdgeCases")).one()
    base = f"/api/v1/projects/{pid}"

    # Pasting after deleting an earlier pasted text must not collide and drop lines
    client.post(
        f"{base}/texts",
        data={"kind": "paste", "pasted": "uno\ndos\ntres", "confirm": "1"},
        headers=pm,
    )
    with get_db_ctx() as s:
        first_id = s.scalars(
            select(ProjectText.id)
            .where(ProjectText.project_id == pid)
            .order_by(ProjectText.position)
        ).first()
    client.post(f"{base}/texts/{first_id}/delete", headers=pm)
    r = client.post(
        f"{base}/texts",
        data={"kind": "paste", "pasted": "cuatro\ncinco", "confirm": "1"},
        headers=pm,
    )
    assert "Se agregaron 2 textos." in r.text and "omitieron" not in r.text

    # Confirming a >1 MB text upload via multipart works up to 5 MB
    big = ("hola mundo " * 10 + "\n") * 11000  # ~1.2 MB
    r_prev = client.post(
        f"{base}/texts",
        data={"kind": "txt"},
        files={"file": ("grande.txt", big.encode(), "text/plain")},
        headers=pm,
    )
    assert r_prev.status_code == 200 and "¿Agregar 11000 textos?" in r_prev.text
    r_conf = client.post(
        f"{base}/texts",
        files={
            "kind": (None, "txt"),
            "filename": (None, "grande.txt"),
            "raw": (None, big),
            "confirm": (None, "1"),
        },
        headers=pm,
    )
    assert r_conf.status_code == 200 and "Se agregaron 11000 textos." in r_conf.text

    # Two reviewers racing on the same pending recording: second cannot overwrite
    client.post(
        f"{base}/members",
        data={"username": ["trec2", "trev2a", "trev2b"]},
        headers=pm,
    )
    client.post(
        f"{base}/consent", data={"adult": "true", "agree": "true"}, headers=rec_user
    )
    with get_db_ctx() as s:
        tid = s.scalars(
            select(ProjectText.id)
            .where(ProjectText.project_id == pid)
            .order_by(ProjectText.position)
        ).first()
    r_up = client.post(
        f"{base}/texts/{tid}/recording",
        files={"audio": ("a", b"v1", "audio/webm")},
        headers=rec_user,
    )
    assert r_up.status_code == 200
    with get_db_ctx() as s:
        rec = s.scalars(select(Recording).where(Recording.text_id == tid)).one()
        rec_id, ver = rec.id, str(rec.updated_at)

    review_url = f"/api/v1/projects/recordings/{rec_id}/review"
    r1 = client.post(
        review_url,
        data={"decision": "rejected", "reason": "Se corta", "version": ver},
        headers=rev1,
    )
    assert r1.status_code == 200

    # Rejected take must not count as completed on /projects list
    list_html = client.post("/api/v1/projects", headers=rec_user).text
    assert "Grabaste 0 de" in list_html

    # Second reviewer with the old version gets a clear message and does not overwrite
    r2 = client.post(
        review_url,
        data={"decision": "approved", "version": ver},
        headers=rev2,
    )
    assert "Otra persona ya revisó" in r2.text
    with get_db_ctx() as s:
        assert s.get(Recording, rec_id).status.value == "rejected"

    # Oversized paste (>5 MB) is refused on preview, and unknown kind with raw returns 400
    r_big_paste = client.post(
        f"{base}/texts",
        data={"kind": "paste", "pasted": "a" * (5 * 1024 * 1024 + 10)},
        headers=pm,
    )
    assert r_big_paste.status_code == 200 and "pasa de 5 MB" in r_big_paste.text
    assert (
        client.post(
            f"{base}/texts",
            data={"kind": "bogus", "raw": "hola"},
            headers=pm,
        ).status_code
        == 400
    )

    # Pasted preview prefix is preserved on confirm
    r_pref = client.post(
        f"{base}/texts",
        data={"kind": "paste", "raw": "seis", "prefix": "20260101", "confirm": "1"},
        headers=pm,
    )
    assert r_pref.status_code == 200 and "Se agregaron 1 textos." in r_pref.text
    with get_db_ctx() as s:
        assert (
            s.scalars(
                select(ProjectText.key).where(
                    ProjectText.project_id == pid, ProjectText.key == "20260101_0001"
                )
            ).one()
            == "20260101_0001"
        )
