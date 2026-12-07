"""Shared access checks, formatting helpers and project list summaries."""

import re
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.db.database import async_get_db
from ....core.dependencies.paths import RuntimeContext, get_default_context
from ....core.exceptions.http_exceptions import ForbiddenException, NotFoundException
from ....core.types import UserRole
from ....models import Project, ProjectMember, ProjectText, Recording
from ...dependencies import get_current_user

Db = Annotated[AsyncSession, Depends(async_get_db)]
Ctx = Annotated[RuntimeContext, Depends(get_default_context)]
CurrentUser = Annotated[dict, Depends(get_current_user)]

# BCP 47, loosely: a 2-3 letter language plus optional subtags (nah, es-MX, zap-Latn)
LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
ROLE_LABEL = {UserRole.user: "grabador(a)", UserRole.reviewer: "revisor(a)"}
LOCAL_TZ = ZoneInfo("America/Mexico_City")


def contact_href(contact: str | None) -> str | None:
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


def parse_language(raw: str | None) -> str | None:
    """Normalized code, None when empty; ValueError when it isn't a code."""
    code = (raw or "").strip()
    if not code:
        return None
    if not LANGUAGE_RE.match(code):
        raise ValueError(
            "El idioma debe ser un código como nah, zap o es-MX (búscalo en Glottolog o ISO 639-3)."
        )
    return code


async def check_access(
    db: AsyncSession, project_id: int, user: dict
) -> tuple[Project, str]:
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


async def require_manage(db: AsyncSession, project_id: int, user: dict) -> Project:
    project, access = await check_access(db, project_id, user)
    if access != "manage":
        raise ForbiddenException("Solo quien administra el proyecto puede hacer esto.")
    return project


def render(
    ctx: RuntimeContext, request: Request, name: str, **context
) -> HTMLResponse:
    return ctx.templates_api.TemplateResponse(
        request=request, name=name, context=context
    )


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
    texts: dict[int, int] = {}
    status: dict[int, dict[str, int]] = {}
    if ids:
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


async def render_list(
    request: Request,
    db: AsyncSession,
    ctx: RuntimeContext,
    user: dict,
    error: str | None = None,
) -> HTMLResponse:
    return render(
        ctx,
        request,
        "projects/list.html",
        **await project_summaries(db, user),
        error=error,
    )
