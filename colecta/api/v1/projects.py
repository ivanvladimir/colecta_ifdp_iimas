"""Projects: managers upload texts and pick members, users record each text,
reviewers approve or reject the recordings. HTMX fragments, like profile.py."""

import json
import os
import re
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
MAX_TRANSCRIPTION_CHARS = 5000
TEXTS_SHOWN = 200
PREVIEW_SHOWN = 10
# BCP 47, loosely: a 2-3 letter language plus optional subtags (nah, es-MX, zap-Latn)
LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
ROLE_LABEL = {UserRole.user: "grabador(a)", UserRole.reviewer: "revisor(a)"}


def _contact_href(contact: str | None) -> str | None:
    """A link for the project contact, only for shapes we recognize: an email,
    a phone number or an http(s) URL. Anything else is shown as plain text,
    so a manager can't plant a javascript: link."""
    if not contact:
        return None
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", contact):
        return f"mailto:{contact}"
    if re.fullmatch(r"https?://\S+", contact):
        return contact
    digits = re.sub(r"[\s().-]", "", contact)
    if re.fullmatch(r"\+?\d{8,15}", digits):
        return f"tel:{digits}"
    return None


def _language(raw: str | None) -> str | None:
    """Normalized code, None when empty; ValueError when it isn't a code."""
    code = (raw or "").strip()
    if not code:
        return None
    if not LANGUAGE_RE.match(code):
        raise ValueError(
            "El idioma debe ser un código como nah, zap o es-MX (búscalo en Glottolog o ISO 639-3)."
        )
    return code


# One-tap rejection reasons; the reviewer can also write their own.
REJECT_REASONS = (
    "Hay ruido de fondo",
    "No se entiende",
    "No coincide con el texto",
    "Se corta",
)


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


async def _consented(db: AsyncSession, project_id: int, user_id: int) -> bool:
    return (
        await db.scalar(
            select(ProjectMember.consented_at).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user_id,
            )
        )
        is not None
    )


def _render(
    ctx: RuntimeContext, request: Request, name: str, **context
) -> HTMLResponse:
    return ctx.templates_api.TemplateResponse(
        request=request, name=name, context=context
    )


# ─── List / create ──────────────────────────────────────────────────────────


async def project_summaries(db: AsyncSession, user: dict) -> dict:
    """The user's projects with text counts and recording counts by status
    (their own recordings for a recorder, everyone's otherwise). Shared by
    the project list and the home page."""
    q = select(Project).order_by(Project.created_at.desc(), Project.id.desc())
    if user["role"] == UserRole.project_manager:
        q = q.where(Project.owner_id == user["id"])
    elif user["role"] != UserRole.admin:
        q = q.join(ProjectMember, ProjectMember.project_id == Project.id).where(
            ProjectMember.user_id == user["id"]
        )
    projects = (await db.scalars(q)).all()
    ids = [p.id for p in projects]
    texts = dict(
        (
            await db.execute(
                select(ProjectText.project_id, func.count())
                .where(ProjectText.project_id.in_(ids))
                .group_by(ProjectText.project_id)
            )
        ).all()
    )
    # What each person needs to know before opening a project
    status: dict[int, dict[str, int]] = {}
    rec_q = (
        select(ProjectText.project_id, Recording.status, func.count())
        .join(ProjectText, ProjectText.id == Recording.text_id)
        .where(ProjectText.project_id.in_(ids))
        .group_by(ProjectText.project_id, Recording.status)
    )
    if user["role"] == UserRole.user:
        rec_q = rec_q.where(Recording.user_id == user["id"])
    for pid, st, n in await db.execute(rec_q):
        status.setdefault(pid, {})[st.value] = n
    return {
        "projects": projects,
        "texts": texts,
        "status": status,
        "role": UserRole(user["role"]).value,
        "can_create": user["role"] in (UserRole.project_manager, UserRole.admin),
    }


async def _render_list(request, db, ctx, user, error=None) -> HTMLResponse:
    return _render(
        ctx,
        request,
        "projects/list.html",
        **await project_summaries(db, user),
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
    language: Annotated[str | None, Form()] = None,
):
    name = name.strip()
    try:
        code = _language(language)
    except ValueError as e:
        return await _render_list(request, db, ctx, user, error=str(e))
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
            language=code,
        )
    )
    await db.commit()
    return await _render_list(request, db, ctx, user)


# ─── Detail, one view per role ──────────────────────────────────────────────


async def _render_detail(
    request,
    db,
    ctx,
    user,
    project,
    access,
    message=None,
    error=None,
    current=None,
    preview=None,
) -> HTMLResponse:
    """`current`: in review, the recording to show first (e.g. after undo).
    `preview`: in manage, texts parsed but not yet added."""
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
        recorded = set(
            await db.scalars(
                select(Recording.text_id)
                .join(ProjectText, ProjectText.id == Recording.text_id)
                .where(ProjectText.project_id == pid)
            )
        )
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
            recorded=recorded,
            role_label=ROLE_LABEL,
            preview=preview,
        )

    if access == "record":
        # Who recorders can ask, and who answers for the recordings (consent).
        common["coordinator"] = await db.scalar(
            select(User.name).where(User.id == project.owner_id)
        )
        common["contact_href"] = _contact_href(project.contact)
        if not await _consented(db, pid, user["id"]):
            return _render(ctx, request, "projects/consent.html", **common)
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
                "transcription": r.transcription if r else None,
                "audio_url": str(request.url_for("recording_audio", recording_id=r.id))
                if r
                else None,
                "delete_url": str(request.url_for("delete_recording", recording_id=r.id))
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
    # One at a time: the oldest, unless the reviewer is coming back to one.
    queue = (
        await db.execute(
            pending_q.order_by(
                Recording.id != (current or 0), Recording.updated_at
            ).limit(1)
        )
    ).all()
    return _render(
        ctx,
        request,
        "projects/review.html",
        **common,
        queue=queue,
        pending_total=pending_total,
        reasons=REJECT_REASONS,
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


@router.post("/{project_id}/consent", response_class=HTMLResponse)
async def consent_htmx(
    project_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
    adult: Annotated[bool, Form()] = False,
    agree: Annotated[bool, Form()] = False,
):
    """A recorder confirms being 18+ and agrees to take part, once per project."""
    project, access = await _access(db, project_id, user)
    if access != "record":
        raise ForbiddenException("Solo los usuarios del proyecto pueden grabar.")
    if not (adult and agree):
        return _render(
            ctx,
            request,
            "projects/consent.html",
            project=project,
            message=None,
            error=None,
            # Keep what they ticked; the form says which box is missing, next to it.
            adult=adult,
            agree=agree,
            contact_href=_contact_href(project.contact),
            coordinator=await db.scalar(
                select(User.name).where(User.id == project.owner_id)
            ),
        )
    member = await db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user["id"],
        )
    )
    if member.consented_at is None:
        member.consented_at = datetime.now(UTC)
        await db.commit()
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
    raw: Annotated[str | None, Form()] = None,
    filename: Annotated[str | None, Form()] = None,
    confirm: Annotated[str | None, Form()] = None,
):
    """Without `confirm`, only shows what would be added; the preview sends
    the parsed source back as `raw` (+ `filename`) with confirm=1."""
    project = await _manage(db, project_id, user)

    def fail(msg: str):
        return _render_detail(request, db, ctx, user, project, "manage", error=msg)

    if raw is not None:
        if len(raw.encode()) > MAX_TEXT_UPLOAD_BYTES:
            return await fail("El archivo pasa de 5 MB.")
        if kind == "txt" and not filename:
            raise BadRequestException("Falta el nombre del archivo.")
    elif kind == "paste":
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
        filename = file.filename
    else:
        raise BadRequestException("Tipo de carga desconocido.")

    existing = set(
        await db.scalars(
            select(ProjectText.key).where(ProjectText.project_id == project_id)
        )
    )
    try:
        if kind == "txt":
            pairs = parse_txt(filename, raw)  # type: ignore[arg-type]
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

    new = [(k, t) for k, t in pairs if k not in existing]
    if confirm != "1":
        return await _render_detail(
            request,
            db,
            ctx,
            user,
            project,
            "manage",
            preview={
                "kind": kind,
                "filename": filename,
                "raw": raw,
                "new": len(new),
                "skipped": len(pairs) - len(new),
                "sample": new[:PREVIEW_SHOWN],
            },
        )

    position = await db.scalar(
        select(func.coalesce(func.max(ProjectText.position), 0)).where(
            ProjectText.project_id == project_id
        )
    )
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
    username: Annotated[list[str] | None, Form()] = None,
):
    project = await _manage(db, project_id, user)
    added, errors = [], []
    for name in dict.fromkeys(u.strip() for u in username or [] if u.strip()):
        target = await db.scalar(
            select(User).where(User.username == name, User.is_deleted.is_(False))
        )
        if target is None:
            errors.append(f"No existe el usuario «{name}».")
        elif target.role not in ROLE_LABEL:
            errors.append(f"«{name}» no es grabador(a) ni revisor(a).")
        elif not await db.scalar(
            select(ProjectMember.id).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == target.id,
            )
        ):
            db.add(ProjectMember(project_id=project_id, user_id=target.id))
            added.append(target.name)
    await db.commit()
    if not added and not errors:
        errors.append("Elige al menos una persona.")
    message = f"Se agregó a: {', '.join(added)}." if added else None
    error = " ".join(errors) or None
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


@router.post("/{project_id}/texts/{text_id}/delete", response_class=HTMLResponse)
async def delete_text_htmx(
    project_id: int, text_id: int, request: Request, db: Db, ctx: Ctx, user: CurrentUser
):
    """Only texts nobody has recorded yet: recordings are the corpus."""
    project = await _manage(db, project_id, user)
    text = await db.get(ProjectText, text_id)
    error = message = None
    if text is None or text.project_id != project_id:
        error = "Ese texto ya no existe."
    elif await db.scalar(select(Recording.id).where(Recording.text_id == text_id)):
        error = "No se puede borrar: alguien ya lo grabó."
    else:
        await db.delete(text)
        await db.commit()
        message = f"Se borró el texto {text.key}."
    return await _render_detail(
        request, db, ctx, user, project, "manage", message=message, error=error
    )


@router.post("/{project_id}/language", response_class=HTMLResponse)
async def set_language_htmx(
    project_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
    language: Annotated[str | None, Form()] = None,
):
    project = await _manage(db, project_id, user)
    try:
        project.language = _language(language)
    except ValueError as e:
        return await _render_detail(
            request, db, ctx, user, project, "manage", error=str(e)
        )
    await db.commit()
    return await _render_detail(
        request, db, ctx, user, project, "manage", message="Idioma guardado."
    )


@router.post("/{project_id}/contact", response_class=HTMLResponse)
async def set_contact_htmx(
    project_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
    contact: Annotated[str | None, Form()] = None,
):
    project = await _manage(db, project_id, user)
    contact = (contact or "").strip() or None
    if contact and len(contact) > 200:
        return await _render_detail(
            request, db, ctx, user, project, "manage",
            error="El contacto pasa de 200 caracteres.",
        )
    project.contact = contact
    await db.commit()
    return await _render_detail(
        request, db, ctx, user, project, "manage", message="Contacto guardado."
    )


# ─── Recording ──────────────────────────────────────────────────────────────


@router.post("/{project_id}/texts/{text_id}/recording")
async def upload_recording(
    project_id: int,
    text_id: int,
    db: Db,
    user: CurrentUser,
    audio: Annotated[UploadFile, File()],
    transcription: Annotated[str, Form()] = "",
) -> dict:
    _, access = await _access(db, project_id, user)
    if access != "record":
        raise ForbiddenException("Solo los usuarios del proyecto pueden grabar.")
    if not await _consented(db, project_id, user["id"]):
        raise ForbiddenException("Primero acepta participar en el proyecto.")
    text = await db.get(ProjectText, text_id)
    if text is None or text.project_id != project_id:
        raise NotFoundException("Texto no encontrado.")
    transcription = transcription.strip() or None
    if transcription and len(transcription) > MAX_TRANSCRIPTION_CHARS:
        raise BadRequestException(
            f"El texto corregido pasa de {MAX_TRANSCRIPTION_CHARS} caracteres."
        )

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
        db.add(
            Recording(
                text_id=text_id,
                user_id=user["id"],
                path=rel,
                mime=mime,
                transcription=transcription,
            )
        )
    else:
        old_path = rec.path
        rec.path, rec.mime, rec.status = rel, mime, RecordingStatus.pending
        rec.transcription = transcription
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


@router.post("/recordings/{recording_id}/delete")
async def delete_recording(recording_id: int, db: Db, user: CurrentUser) -> dict:
    """The recorder removes their own take, approved ones included (it is their
    voice); the text goes back to "to record"."""
    rec = await db.get(Recording, recording_id)
    if rec is None or rec.user_id != user["id"]:
        raise NotFoundException("Grabación no encontrada.")
    path = rec.path
    await db.delete(rec)
    await db.commit()
    # Only after the commit, so a failed delete never leaves the row without its file.
    (settings.RECORDINGS_DIR_PATH / path).unlink(missing_ok=True)
    return {"status": "ok"}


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
    reason: Annotated[str | None, Form()] = None,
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
            current=rec.id,
        )
    comment = (comment or "").strip()
    if decision == RecordingStatus.rejected:
        # Whoever recorded needs to know what to change.
        comment = ". ".join(x for x in ((reason or "").strip(), comment) if x)
        if not comment:
            return await _render_detail(
                request,
                db,
                ctx,
                user,
                project,
                "review",
                error="Para rechazar, elige o escribe el motivo.",
                current=rec.id,
            )
    rec.status = decision
    rec.reviewer_id = user["id"]
    rec.review_comment = comment[:2000] or None
    rec.reviewed_at = datetime.now(UTC)
    await db.commit()
    author = await db.get(User, rec.user_id)
    snippet = text.content if len(text.content) <= 40 else text.content[:39] + "…"  # type: ignore[union-attr]
    verb = "Aprobada" if decision == RecordingStatus.approved else "Rechazada"
    response = await _render_detail(request, db, ctx, user, project, "review")
    # Read by page.html: a toast naming the decision, with Deshacer.
    response.headers["HX-Trigger"] = json.dumps(
        {
            "review-done": {
                "message": f"{verb}: «{snippet}» de {author.name}",  # type: ignore[union-attr]
                "undo": str(request.url_for("undo_review_htmx", recording_id=rec.id)),
            }
        }
    )
    return response


@router.post("/recordings/{recording_id}/undo", response_class=HTMLResponse)
async def undo_review_htmx(
    recording_id: int, request: Request, db: Db, ctx: Ctx, user: CurrentUser
):
    """Back to pending, if this reviewer decided it and nothing changed since."""
    rec = await db.get(Recording, recording_id)
    if rec is None:
        raise NotFoundException("Grabación no encontrada.")
    text = await db.get(ProjectText, rec.text_id)
    project, access = await _access(db, text.project_id, user)  # type: ignore[union-attr]
    if access != "review":
        raise ForbiddenException("Solo los revisores del proyecto pueden revisar.")
    # A re-recorded take is pending again with no reviewer: nothing left to undo.
    if rec.status == RecordingStatus.pending or rec.reviewer_id != user["id"]:
        return await _render_detail(
            request,
            db,
            ctx,
            user,
            project,
            "review",
            error="Ya no se puede deshacer: la grabación cambió.",
        )
    rec.status = RecordingStatus.pending
    rec.reviewer_id = rec.review_comment = rec.reviewed_at = None
    await db.commit()
    return await _render_detail(
        request,
        db,
        ctx,
        user,
        project,
        "review",
        message="Decisión deshecha: revísala otra vez.",
        current=rec.id,
    )
