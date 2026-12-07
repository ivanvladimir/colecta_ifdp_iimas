"""Recording flow: consent, uploading takes, streaming and deleting audio."""

import os
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import anyio
from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import CursorResult, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.config import settings
from ....core.dependencies.paths import RuntimeContext
from ....core.exceptions.http_exceptions import (
    BadRequestException,
    ForbiddenException,
    NotFoundException,
)
from ....models import (
    Project,
    ProjectMember,
    ProjectText,
    Recording,
    RecordingStatus,
    User,
)
from .common import Ctx, CurrentUser, Db, check_access, contact_href, render

router = APIRouter()

# What MediaRecorder produces across browsers (Chrome/Firefox: webm/ogg, Safari: mp4)
AUDIO_EXT = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
}
MAX_TRANSCRIPTION_CHARS = 5000


async def has_consented(db: AsyncSession, project_id: int, user_id: int) -> bool:
    return (
        await db.scalar(
            select(ProjectMember.consented_at).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user_id,
            )
        )
        is not None
    )


async def render_record(
    request: Request,
    db: AsyncSession,
    ctx: RuntimeContext,
    user: dict,
    project: Project,
    message: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    pid = project.id
    # Who recorders can ask, and who answers for the recordings (consent).
    common = {
        "project": project,
        "message": message,
        "error": error,
        "coordinator": await db.scalar(
            select(User.name).where(User.id == project.owner_id)
        ),
        "contact_href": contact_href(project.contact),
    }
    if not await has_consented(db, pid, user["id"]):
        return render(ctx, request, "projects/consent.html", **common)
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
    return render(ctx, request, "projects/record.html", **common, texts=texts)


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
    project, access = await check_access(db, project_id, user)
    if access != "record":
        raise ForbiddenException("Solo los usuarios del proyecto pueden grabar.")
    if not (adult and agree):
        return render(
            ctx,
            request,
            "projects/consent.html",
            project=project,
            message=None,
            error=None,
            # Keep what they ticked; the form says which box is missing, next to it.
            adult=adult,
            agree=agree,
            contact_href=contact_href(project.contact),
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
    if member is None:
        raise ForbiddenException("No tienes acceso a este proyecto.")
    if member.consented_at is None:
        member.consented_at = datetime.now(UTC)
        await db.commit()
    return await render_record(request, db, ctx, user, project)


@router.post("/{project_id}/texts/{text_id}/recording")
async def upload_recording(
    project_id: int,
    text_id: int,
    request: Request,
    db: Db,
    user: CurrentUser,
    audio: Annotated[UploadFile, File()],
    transcription: Annotated[str, Form()] = "",
) -> dict:
    _, access = await check_access(db, project_id, user)
    if access != "record":
        raise ForbiddenException("Solo los usuarios del proyecto pueden grabar.")
    if not await has_consented(db, project_id, user["id"]):
        raise ForbiddenException("Primero acepta participar en el proyecto.")
    text = await db.get(ProjectText, text_id)
    if text is None or text.project_id != project_id:
        raise NotFoundException("Texto no encontrado.")
    clean_transcription: str | None = transcription.strip() or None
    if clean_transcription and len(clean_transcription) > MAX_TRANSCRIPTION_CHARS:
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

    # Unique filename per upload so concurrent takes never collide or overwrite
    # an existing (possibly concurrently approved) file before the DB commits.
    rel = f"{project_id}/{text_id}_{user['id']}_{secrets.token_hex(6)}.{ext}"
    dest = settings.RECORDINGS_DIR_PATH / rel
    await anyio.to_thread.run_sync(_write_atomic, dest, data)

    old_path: str | None = None
    rec_id: int | None = None
    try:
        if rec is None:
            new_rec = Recording(
                text_id=text_id,
                user_id=user["id"],
                path=rel,
                mime=mime,
                transcription=clean_transcription,
            )
            db.add(new_rec)
            await db.commit()
            rec_id = new_rec.id
        else:
            old_path = rec.path
            # Guard in SQL so an approval that committed concurrently wins.
            res: CursorResult = await db.execute(  # type: ignore[assignment]
                update(Recording)
                .where(
                    Recording.id == rec.id,
                    Recording.status != RecordingStatus.approved,
                )
                .values(
                    path=rel,
                    mime=mime,
                    status=RecordingStatus.pending,
                    transcription=clean_transcription,
                    reviewer_id=None,
                    review_comment=None,
                    reviewed_at=None,
                    updated_at=datetime.now(UTC),
                )
            )
            if res.rowcount == 0:
                await db.rollback()
                dest.unlink(missing_ok=True)
                raise BadRequestException("Esta grabación ya fue aprobada.")
            await db.commit()
            rec_id = rec.id
    except IntegrityError:
        await db.rollback()
        dest.unlink(missing_ok=True)
        existing_id = await db.scalar(
            select(Recording.id).where(
                Recording.text_id == text_id, Recording.user_id == user["id"]
            )
        )
        # Only a double-submit has a winning row; otherwise the text was deleted
        # mid-upload (FK failure) and returning 200 would wipe the browser's copy.
        if existing_id is None:
            raise NotFoundException("Texto no encontrado.")
        rec_id = existing_id
    except BaseException:
        await db.rollback()
        dest.unlink(missing_ok=True)
        raise

    # Only after the commit, so a failed save never leaves the row pointing
    # at a deleted file.
    if old_path and old_path != rel:
        (settings.RECORDINGS_DIR_PATH / old_path).unlink(missing_ok=True)

    return {
        "status": "ok",
        "audio_url": str(request.url_for("recording_audio", recording_id=rec_id)),
        "delete_url": str(request.url_for("delete_recording", recording_id=rec_id)),
    }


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
    """A failed write never leaves a half file on disk."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f"{dest.name}.{secrets.token_hex(4)}.part")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


@router.get("/recordings/{recording_id}/audio")
async def recording_audio(recording_id: int, db: Db, user: CurrentUser):
    rec = await db.get(Recording, recording_id)
    if rec is None:
        raise NotFoundException("Grabación no encontrada.")
    text = await db.get(ProjectText, rec.text_id)
    _, access = await check_access(db, text.project_id, user)  # type: ignore[union-attr]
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
