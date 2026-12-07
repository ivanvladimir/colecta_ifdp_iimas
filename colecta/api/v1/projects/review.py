"""Review flow: queue, approve/reject decisions and undo."""

import json
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.dependencies.paths import RuntimeContext
from ....core.exceptions.http_exceptions import (
    BadRequestException,
    ForbiddenException,
    NotFoundException,
)
from ....models import Project, ProjectText, Recording, RecordingStatus, User
from .common import Ctx, CurrentUser, Db, check_access, render

router = APIRouter()

# One-tap rejection reasons; the reviewer can also write their own.
REJECT_REASONS = (
    "Hay ruido de fondo",
    "No se entiende",
    "No coincide con el texto",
    "Se corta",
)


async def render_review(
    request: Request,
    db: AsyncSession,
    ctx: RuntimeContext,
    project: Project,
    message: str | None = None,
    error: str | None = None,
    current: int | None = None,
) -> HTMLResponse:
    """`current`: the recording to show first (e.g. after undo)."""
    pending_q = (
        select(Recording, ProjectText, User)
        .join(ProjectText, ProjectText.id == Recording.text_id)
        .join(User, User.id == Recording.user_id)
        .where(
            ProjectText.project_id == project.id,
            Recording.status == RecordingStatus.pending,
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
    return render(
        ctx,
        request,
        "projects/review.html",
        project=project,
        message=message,
        error=error,
        queue=queue,
        pending_total=pending_total,
        reasons=REJECT_REASONS,
    )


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
    project, access = await check_access(db, text.project_id, user)  # type: ignore[union-attr]
    if access != "review":
        raise ForbiddenException("Solo los revisores del proyecto pueden revisar.")
    if decision == RecordingStatus.pending:
        raise BadRequestException("Decisión no válida.")
    if rec.status != RecordingStatus.pending:
        return await render_review(
            request,
            db,
            ctx,
            project,
            error="Otra persona ya revisó esa grabación; aquí tienes la siguiente.",
        )
    # Same str() the form renders; changes whenever the audio is replaced
    if str(rec.updated_at) != version:
        return await render_review(
            request,
            db,
            ctx,
            project,
            error="La grabación cambió desde que cargaste la página: escúchala de nuevo.",
            current=rec.id,
        )
    comment = (comment or "").strip()
    if decision == RecordingStatus.rejected:
        # Whoever recorded needs to know what to change.
        comment = ". ".join(x for x in ((reason or "").strip(), comment) if x)
        if not comment:
            return await render_review(
                request,
                db,
                ctx,
                project,
                error="Para rechazar, elige o escribe el motivo.",
                current=rec.id,
            )
    now = datetime.now(UTC)
    expected_path = rec.path
    # Match `path` too so a concurrent re-recording (still pending) is never approved unheard.
    res: CursorResult = await db.execute(  # type: ignore[assignment]
        update(Recording)
        .where(
            Recording.id == rec.id,
            Recording.status == RecordingStatus.pending,
            Recording.path == expected_path,
        )
        .values(
            status=decision,
            reviewer_id=user["id"],
            review_comment=comment[:2000] or None,
            reviewed_at=now,
            updated_at=now,
        )
    )
    if res.rowcount == 0:
        await db.rollback()
        latest = await db.get(Recording, rec.id)
        if latest and latest.status == RecordingStatus.pending:
            return await render_review(
                request,
                db,
                ctx,
                project,
                error="La grabación cambió desde que cargaste la página: escúchala de nuevo.",
                current=rec.id,
            )
        return await render_review(
            request,
            db,
            ctx,
            project,
            error="Otra persona ya revisó esa grabación; aquí tienes la siguiente.",
        )
    await db.commit()
    author = await db.get(User, rec.user_id)
    snippet = text.content if len(text.content) <= 40 else text.content[:39] + "…"  # type: ignore[union-attr]
    verb = "Aprobada" if decision == RecordingStatus.approved else "Rechazada"
    response = await render_review(request, db, ctx, project)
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
    project, access = await check_access(db, text.project_id, user)  # type: ignore[union-attr]
    if access != "review":
        raise ForbiddenException("Solo los revisores del proyecto pueden revisar.")
    # A re-recorded take is pending again with no reviewer: nothing left to undo.
    if rec.status == RecordingStatus.pending or rec.reviewer_id != user["id"]:
        return await render_review(
            request,
            db,
            ctx,
            project,
            error="Ya no se puede deshacer: la grabación cambió.",
        )
    rec.status = RecordingStatus.pending
    rec.reviewer_id = rec.review_comment = rec.reviewed_at = None
    rec.updated_at = datetime.now(UTC)
    await db.commit()
    return await render_review(
        request,
        db,
        ctx,
        project,
        message="Decisión deshecha: revísala otra vez.",
        current=rec.id,
    )
