"""Projects: managers upload texts and pick members, users record each text,
reviewers approve or reject the recordings. HTMX fragments, like profile.py."""

import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.config import settings
from ...core.db.database import async_get_db
from ...core.dependencies.paths import RuntimeContext, get_default_context
from ...core.exceptions.http_exceptions import (
    BadRequestException,
    ForbiddenException,
    NotFoundException,
)
from ...core.types import UserRole
from ...models import (
    Project,
    ProjectMember,
    ProjectText,
    Recording,
    RecordingStatus,
    User,
)
from ...utils.texts import check_lengths, parse_csv, parse_pasted, parse_txt
from ..dependencies import get_current_manager, get_current_user

router = APIRouter(prefix="/projects", tags=["projects"])

Db = Annotated[AsyncSession, Depends(async_get_db)]
Ctx = Annotated[RuntimeContext, Depends(get_default_context)]
CurrentUser = Annotated[dict, Depends(get_current_user)]

# What MediaRecorder produces across browsers (Chrome/Firefox: webm/ogg, Safari: mp4)
AUDIO_EXT = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
}
MAX_TEXT_UPLOAD_BYTES = 5 * 1024 * 1024
TEXTS_SHOWN = 200
REVIEW_BATCH = 20


async def _access(db: AsyncSession, project_id: int, user: dict) -> tuple[Project, str]:
    """The project and what `user` may do in it: manage, record or review."""
    project = await db.get(Project, project_id)
    if project is None:
        raise NotFoundException("Proyecto no encontrado.")
    role = user["role"]
    if role == UserRole.admin or (
        role == UserRole.project_manager and project.owner_id == user["id"]
    ):
        return project, "manage"
    if role in (UserRole.user, UserRole.reviewer) and await db.scalar(
        select(ProjectMember.id).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user["id"],
        )
    ):
        return project, "record" if role == UserRole.user else "review"
    raise ForbiddenException("No tienes acceso a este proyecto.")


def _render(
    ctx: RuntimeContext, request: Request, name: str, **context
) -> HTMLResponse:
    return ctx.templates_api.TemplateResponse(
        request=request, name=name, context=context
    )


# ─── List / create ──────────────────────────────────────────────────────────


async def _render_list(request, db, ctx, user, error=None) -> HTMLResponse:
    q = select(Project).order_by(Project.created_at.desc(), Project.id.desc())
    if user["role"] == UserRole.project_manager:
        q = q.where(Project.owner_id == user["id"])
    elif user["role"] != UserRole.admin:
        q = q.join(ProjectMember, ProjectMember.project_id == Project.id).where(
            ProjectMember.user_id == user["id"]
        )
    return _render(
        ctx,
        request,
        "projects/list.html",
        projects=(await db.scalars(q)).all(),
        can_create=user["role"] in (UserRole.project_manager, UserRole.admin),
        error=error,
    )


@router.post("", response_class=HTMLResponse)
async def projects_htmx(request: Request, db: Db, ctx: Ctx, user: CurrentUser):
    return await _render_list(request, db, ctx, user)


@router.post("/create", response_class=HTMLResponse)
async def create_project_htmx(
    request: Request,
    db: Db,
    ctx: Ctx,
    name: Annotated[str, Form()],
    user: Annotated[dict, Depends(get_current_manager)],
    description: Annotated[str | None, Form()] = None,
):
    name = name.strip()
    if not name or len(name) > 200:
        return await _render_list(
            request,
            db,
            ctx,
            user,
            error="El nombre debe tener entre 1 y 200 caracteres.",
        )
    db.add(
        Project(
            name=name,
            owner_id=user["id"],
            description=(description or "").strip() or None,
        )
    )
    await db.commit()
    return await _render_list(request, db, ctx, user)


# ─── Detail, one view per role ──────────────────────────────────────────────


async def _render_detail(
    request, db, ctx, user, project, access, message=None, error=None
) -> HTMLResponse:
    common = {"project": project, "message": message, "error": error}
    pid = project.id
    total = await db.scalar(
        select(func.count(ProjectText.id)).where(ProjectText.project_id == pid)
    )

    if access == "manage":
        texts = (
            await db.scalars(
                select(ProjectText)
                .where(ProjectText.project_id == pid)
                .order_by(ProjectText.position)
                .limit(TEXTS_SHOWN)
            )
        ).all()
        members = (
            await db.scalars(
                select(User)
                .join(ProjectMember, ProjectMember.user_id == User.id)
                .where(ProjectMember.project_id == pid)
                .order_by(User.role, User.username)
            )
        ).all()
        progress: dict[int, dict[str, int]] = {}
        for uid, status, n in await db.execute(
            select(Recording.user_id, Recording.status, func.count())
            .join(ProjectText, ProjectText.id == Recording.text_id)
            .where(ProjectText.project_id == pid)
            .group_by(Recording.user_id, Recording.status)
        ):
            progress.setdefault(uid, {})[status.value] = n
        member_ids = {m.id for m in members}
        candidates = [
            u
            for u in await db.scalars(
                select(User)
                .where(
                    User.role.in_([UserRole.user, UserRole.reviewer]),
                    User.is_deleted.is_(False),
                )
                .order_by(User.username)
            )
            if u.id not in member_ids
        ]
        return _render(
            ctx,
            request,
            "projects/manage.html",
            **common,
            texts=texts,
            total=total,
            members=members,
            progress=progress,
            candidates=candidates,
        )

    if access == "record":
        rows = (
            await db.execute(
                select(ProjectText, Recording)
                .outerjoin(
                    Recording,
                    (Recording.text_id == ProjectText.id)
                    & (Recording.user_id == user["id"]),
                )
                .where(ProjectText.project_id == pid)
                .order_by(ProjectText.position)
            )
        ).all()
        # The page steps through the texts itself (no round trip per text),
        # so it gets them all up front.
        texts = [
            {
                "id": t.id,
                "key": t.key,
                "content": t.content,
                "status": r.status.value if r else None,
                "comment": r.review_comment if r else None,
                "audio_url": str(request.url_for("recording_audio", recording_id=r.id))
                if r
                else None,
                "upload_url": str(
                    request.url_for("upload_recording", project_id=pid, text_id=t.id)
                ),
            }
            for t, r in rows
        ]
        return _render(ctx, request, "projects/record.html", **common, texts=texts)

    pending_q = (
        select(Recording, ProjectText, User)
        .join(ProjectText, ProjectText.id == Recording.text_id)
        .join(User, User.id == Recording.user_id)
        .where(
            ProjectText.project_id == pid, Recording.status == RecordingStatus.pending
        )
    )
    pending_total = await db.scalar(
        select(func.count()).select_from(pending_q.subquery())
    )
    queue = (
        await db.execute(pending_q.order_by(Recording.updated_at).limit(REVIEW_BATCH))
    ).all()
    return _render(
        ctx,
        request,
        "projects/review.html",
        **common,
        queue=queue,
        pending_total=pending_total,
    )


@router.post("/{project_id}", response_class=HTMLResponse)
async def project_htmx(
    project_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
):
    project, access = await _access(db, project_id, user)
    return await _render_detail(request, db, ctx, user, project, access)


async def _manage(db, project_id, user) -> Project:
    project, access = await _access(db, project_id, user)
    if access != "manage":
        raise ForbiddenException("Solo quien administra el proyecto puede hacer esto.")
    return project


# ─── Manager actions ────────────────────────────────────────────────────────


@router.post("/{project_id}/texts", response_class=HTMLResponse)
async def upload_texts_htmx(
    project_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
    kind: Annotated[str, Form()],
    file: Annotated[UploadFile | None, File()] = None,
    pasted: Annotated[str | None, Form()] = None,
):
    project = await _manage(db, project_id, user)

    def fail(msg: str):
        return _render_detail(request, db, ctx, user, project, "manage", error=msg)

    if kind == "paste":
        raw = pasted or ""
    elif kind in ("txt", "csv"):
        if file is None or not file.filename:
            return await fail("Elige un archivo.")
        data = await file.read(MAX_TEXT_UPLOAD_BYTES + 1)
        if len(data) > MAX_TEXT_UPLOAD_BYTES:
            return await fail("El archivo pasa de 5 MB.")
        try:
            raw = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return await fail("El archivo debe estar en UTF-8.")
    else:
        raise BadRequestException("Tipo de carga desconocido.")

    existing = set(
        await db.scalars(
            select(ProjectText.key).where(ProjectText.project_id == project_id)
        )
    )
    try:
        if kind == "txt":
            pairs = parse_txt(file.filename, raw)  # type: ignore[union-attr]
        elif kind == "csv":
            pairs = parse_csv(raw)
        else:
            prefix = date.today().strftime("%Y%m%d")
            pairs = parse_pasted(
                raw, prefix, sum(k.startswith(prefix + "_") for k in existing)
            )
        check_lengths(pairs)
    except ValueError as e:
        return await fail(str(e))
    if not pairs:
        return await fail("No se encontró ningún texto.")

    position = await db.scalar(
        select(func.coalesce(func.max(ProjectText.position), 0)).where(
            ProjectText.project_id == project_id
        )
    )
    new = [(k, t) for k, t in pairs if k not in existing]
    for i, (key, content) in enumerate(new, position + 1):
        db.add(ProjectText(project_id=project_id, key=key, content=content, position=i))
    await db.commit()
    skipped = len(pairs) - len(new)
    message = f"Se agregaron {len(new)} textos." + (
        f" Se omitieron {skipped} con un id que ya existía." if skipped else ""
    )
    return await _render_detail(
        request, db, ctx, user, project, "manage", message=message
    )


@router.post("/{project_id}/members", response_class=HTMLResponse)
async def add_member_htmx(
    project_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
    username: Annotated[str, Form()],
):
    project = await _manage(db, project_id, user)
    target = await db.scalar(
        select(User).where(
            User.username == username.strip(), User.is_deleted.is_(False)
        )
    )
    error = message = None
    if target is None:
        error = f"No existe el usuario «{username.strip()}»."
    elif target.role not in (UserRole.user, UserRole.reviewer):
        error = "Solo se pueden agregar usuarios con rol user o reviewer."
    elif await db.scalar(
        select(ProjectMember.id).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == target.id
        )
    ):
        message = f"«{target.username}» ya es miembro."
    else:
        db.add(ProjectMember(project_id=project_id, user_id=target.id))
        await db.commit()
        message = f"Se agregó a «{target.username}»."
    return await _render_detail(
        request, db, ctx, user, project, "manage", message=message, error=error
    )


@router.post("/{project_id}/members/{user_id}/remove", response_class=HTMLResponse)
async def remove_member_htmx(
    project_id: int, user_id: int, request: Request, db: Db, ctx: Ctx, user: CurrentUser
):
    """Their recordings stay; they just lose access to the project."""
    project = await _manage(db, project_id, user)
    member = await db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
        )
    )
    if member:
        await db.delete(member)
        await db.commit()
    return await _render_detail(
        request, db, ctx, user, project, "manage", message="Miembro quitado."
    )


# ─── Recording ──────────────────────────────────────────────────────────────


@router.post("/{project_id}/texts/{text_id}/recording")
async def upload_recording(
    project_id: int,
    text_id: int,
    db: Db,
    user: CurrentUser,
    audio: Annotated[UploadFile, File()],
) -> dict:
    _, access = await _access(db, project_id, user)
    if access != "record":
        raise ForbiddenException("Solo los usuarios del proyecto pueden grabar.")
    text = await db.get(ProjectText, text_id)
    if text is None or text.project_id != project_id:
        raise NotFoundException("Texto no encontrado.")

    limit = settings.MAX_RECORDING_MB * 1024 * 1024
    data = await audio.read(limit + 1)
    if not data:
        raise BadRequestException("La grabación está vacía.")
    if len(data) > limit:
        raise BadRequestException(
            f"La grabación pasa de {settings.MAX_RECORDING_MB} MB."
        )
    mime = (audio.content_type or "").split(";")[0].strip().lower()
    if mime not in AUDIO_EXT:
        # Some browsers send blobs as application/octet-stream: go by the bytes.
        mime = _sniff_audio(data) or mime
    ext = AUDIO_EXT.get(mime)
    if ext is None:
        raise BadRequestException(
            f"Formato de audio no admitido: {mime or 'desconocido'}."
        )

    rec = await db.scalar(
        select(Recording).where(
            Recording.text_id == text_id, Recording.user_id == user["id"]
        )
    )
    if rec and rec.status == RecordingStatus.approved:
        raise BadRequestException("Esta grabación ya fue aprobada.")

    rel = f"{project_id}/{text_id}_{user['id']}.{ext}"
    dest = settings.RECORDINGS_DIR_PATH / rel
    await anyio.to_thread.run_sync(_write_atomic, dest, data)

    old_path = None
    if rec is None:
        db.add(Recording(text_id=text_id, user_id=user["id"], path=rel, mime=mime))
    else:
        old_path = rec.path
        rec.path, rec.mime, rec.status = rel, mime, RecordingStatus.pending
        rec.reviewer_id = rec.review_comment = rec.reviewed_at = None
        # Set by hand: a same-format re-take changes no other column, and the
        # review form uses this to spot audio replaced after it was loaded.
        rec.updated_at = datetime.now(UTC)
    try:
        await db.commit()
    except IntegrityError:
        # Double submit: the other request inserted the row first and the
        # file is on disk either way.
        await db.rollback()
        return {"status": "ok"}
    # Only after the commit, so a failed save never leaves the row pointing
    # at a deleted file.
    if old_path and old_path != rel:  # browser changed format: drop the old file
        (settings.RECORDINGS_DIR_PATH / old_path).unlink(missing_ok=True)
    return {"status": "ok"}


def _sniff_audio(head: bytes) -> str | None:
    """Audio type from the file's magic bytes, for the formats in AUDIO_EXT."""
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head[4:8] == b"ftyp":
        return "audio/mp4"
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    return None


def _write_atomic(dest: Path, data: bytes) -> None:
    """A failed write never leaves a half file in place of a good one."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, dest)


@router.get("/recordings/{recording_id}/audio")
async def recording_audio(recording_id: int, db: Db, user: CurrentUser):
    rec = await db.get(Recording, recording_id)
    if rec is None:
        raise NotFoundException("Grabación no encontrada.")
    text = await db.get(ProjectText, rec.text_id)
    _, access = await _access(db, text.project_id, user)  # type: ignore[union-attr]
    if access == "record" and rec.user_id != user["id"]:
        raise ForbiddenException("No tienes acceso a esta grabación.")
    path = settings.RECORDINGS_DIR_PATH / rec.path
    if not path.is_file():
        raise NotFoundException("Falta el archivo de audio.")
    return FileResponse(
        path, media_type=rec.mime, headers={"Cache-Control": "private, no-store"}
    )


# ─── Review ─────────────────────────────────────────────────────────────────


@router.post("/recordings/{recording_id}/review", response_class=HTMLResponse)
async def review_recording_htmx(
    recording_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
    decision: Annotated[RecordingStatus, Form()],
    version: Annotated[str, Form()],
    comment: Annotated[str | None, Form()] = None,
):
    rec = await db.get(Recording, recording_id)
    if rec is None:
        raise NotFoundException("Grabación no encontrada.")
    text = await db.get(ProjectText, rec.text_id)
    project, access = await _access(db, text.project_id, user)  # type: ignore[union-attr]
    if access != "review":
        raise ForbiddenException("Solo los revisores del proyecto pueden revisar.")
    if decision == RecordingStatus.pending:
        raise BadRequestException("Decisión no válida.")
    # Same str() the form renders; changes whenever the audio is replaced
    if str(rec.updated_at) != version:
        return await _render_detail(
            request,
            db,
            ctx,
            user,
            project,
            "review",
            error="La grabación cambió desde que cargaste la página: escúchala de nuevo.",
        )
    rec.status = decision
    rec.reviewer_id = user["id"]
    rec.review_comment = (comment or "").strip()[:2000] or None
    rec.reviewed_at = datetime.now(UTC)
    await db.commit()
    return await _render_detail(request, db, ctx, user, project, "review")
