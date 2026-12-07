"""Project management: list/create, text uploads, members and settings."""

import re
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import CursorResult, delete, exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.formparsers import MultiPartException

from ....core.dependencies.paths import RuntimeContext
from ....core.exceptions.http_exceptions import BadRequestException
from ....core.types import UserRole
from ....models import Project, ProjectMember, ProjectText, Recording, User
from ....utils.texts import check_lengths, parse_csv, parse_pasted, parse_txt
from ...dependencies import get_current_manager
from .common import (
    LOCAL_TZ,
    ROLE_LABEL,
    Ctx,
    CurrentUser,
    Db,
    parse_language,
    render,
    render_list,
    require_manage,
)

router = APIRouter()

MAX_TEXT_UPLOAD_BYTES = 5 * 1024 * 1024
TEXTS_SHOWN = 200
PREVIEW_SHOWN = 10
_DATE_PREFIX_RE = re.compile(r"^\d{8}$")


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
        code = parse_language(language)
    except ValueError as e:
        return await render_list(request, db, ctx, user, error=str(e))
    if not name or len(name) > 200:
        return await render_list(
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
    return await render_list(request, db, ctx, user)


async def render_manage(
    request: Request,
    db: AsyncSession,
    ctx: RuntimeContext,
    project: Project,
    message: str | None = None,
    error: str | None = None,
    preview: dict | None = None,
) -> HTMLResponse:
    pid = project.id
    total = await db.scalar(
        select(func.count(ProjectText.id)).where(ProjectText.project_id == pid)
    )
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
    shown_ids = [t.id for t in texts]
    recorded = (
        set(
            await db.scalars(
                select(Recording.text_id)
                .where(Recording.text_id.in_(shown_ids))
                .distinct()
            )
        )
        if shown_ids
        else set()
    )
    return render(
        ctx,
        request,
        "projects/manage.html",
        project=project,
        message=message,
        error=error,
        texts=texts,
        total=total,
        members=members,
        progress=progress,
        candidates=candidates,
        recorded=recorded,
        role_label=ROLE_LABEL,
        preview=preview,
    )


@router.post("/{project_id}/texts", response_class=HTMLResponse)
async def upload_texts_htmx(
    project_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
):
    """Without `confirm`, only shows what would be added; the preview sends
    the parsed source back as `raw` (+ `filename` / `prefix`) with confirm=1."""
    project = await require_manage(db, project_id, user)

    def fail(msg: str):
        return render_manage(request, db, ctx, project, error=msg)

    # Starlette's default max_part_size is 1 MB; allow the full 5 MB text limit
    # when the preview form posts `raw` back on confirm.
    try:
        form = await request.form(max_part_size=MAX_TEXT_UPLOAD_BYTES * 3)
    except MultiPartException:
        return await fail("El archivo pasa de 5 MB.")

    def _field(name: str) -> str | None:
        val = form.get(name)
        return val if isinstance(val, str) else None

    kind = _field("kind") or ""
    if kind not in ("txt", "csv", "paste"):
        raise BadRequestException("Tipo de carga desconocido.")

    pasted = _field("pasted")
    raw = _field("raw")
    filename = _field("filename")
    prefix_arg = _field("prefix")
    confirm = _field("confirm")
    uploaded = form.get("file")
    file = uploaded if isinstance(uploaded, StarletteUploadFile) else None

    if raw is not None:
        if kind == "txt" and not filename:
            raise BadRequestException("Falta el nombre del archivo.")
    elif kind == "paste":
        raw = pasted or ""
    else:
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

    if len(raw.encode()) > MAX_TEXT_UPLOAD_BYTES:
        return await fail("El archivo pasa de 5 MB.")

    existing = set(
        await db.scalars(
            select(ProjectText.key).where(ProjectText.project_id == project_id)
        )
    )
    prefix: str | None = None
    try:
        if kind == "txt":
            pairs = parse_txt(filename, raw)  # type: ignore[arg-type]
        elif kind == "csv":
            pairs = parse_csv(raw)
        else:
            prefix = (
                prefix_arg
                if prefix_arg and _DATE_PREFIX_RE.match(prefix_arg)
                else datetime.now(LOCAL_TZ).date().strftime("%Y%m%d")
            )
            head = prefix + "_"
            last = max(
                (
                    int(suffix)
                    for k in existing
                    if k.startswith(head) and (suffix := k[len(head) :]).isdigit()
                ),
                default=0,
            )
            pairs = parse_pasted(raw, prefix, last)
        check_lengths(pairs)
    except ValueError as e:
        return await fail(str(e))
    if not pairs:
        return await fail("No se encontró ningún texto.")

    new = [(k, t) for k, t in pairs if k not in existing]
    if confirm != "1":
        return await render_manage(
            request,
            db,
            ctx,
            project,
            preview={
                "kind": kind,
                "filename": filename,
                "prefix": prefix,
                "raw": raw,
                "new": len(new),
                "skipped": len(pairs) - len(new),
                "sample": new[:PREVIEW_SHOWN],
            },
        )

    position = (
        await db.scalar(
            select(func.coalesce(func.max(ProjectText.position), 0)).where(
                ProjectText.project_id == project_id
            )
        )
        or 0
    )
    for i, (key, content) in enumerate(new, position + 1):
        db.add(ProjectText(project_id=project_id, key=key, content=content, position=i))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        return await fail(
            "Esos textos ya se agregaron al mismo tiempo; revisa la lista."
        )
    skipped = len(pairs) - len(new)
    message = f"Se agregaron {len(new)} textos." + (
        f" Se omitieron {skipped} con un id que ya existía." if skipped else ""
    )
    return await render_manage(request, db, ctx, project, message=message)


@router.post("/{project_id}/members", response_class=HTMLResponse)
async def add_member_htmx(
    project_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
    username: Annotated[list[str] | None, Form()] = None,
):
    project = await require_manage(db, project_id, user)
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
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        return await render_manage(
            request,
            db,
            ctx,
            project,
            error="Alguien más agregó a una de esas personas al mismo tiempo; revisa la lista.",
        )
    if not added and not errors:
        errors.append("Elige al menos una persona.")
    message = f"Se agregó a: {', '.join(added)}." if added else None
    error = " ".join(errors) or None
    return await render_manage(
        request, db, ctx, project, message=message, error=error
    )


@router.post("/{project_id}/members/{user_id}/remove", response_class=HTMLResponse)
async def remove_member_htmx(
    project_id: int, user_id: int, request: Request, db: Db, ctx: Ctx, user: CurrentUser
):
    """Their recordings stay; they just lose access to the project."""
    project = await require_manage(db, project_id, user)
    member = await db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
        )
    )
    if member:
        await db.delete(member)
        await db.commit()
    return await render_manage(request, db, ctx, project, message="Miembro quitado.")


@router.post("/{project_id}/texts/{text_id}/delete", response_class=HTMLResponse)
async def delete_text_htmx(
    project_id: int, text_id: int, request: Request, db: Db, ctx: Ctx, user: CurrentUser
):
    """Only texts nobody has recorded yet: recordings are the corpus."""
    project = await require_manage(db, project_id, user)
    text = await db.get(ProjectText, text_id)
    error = message = None
    if text is None or text.project_id != project_id:
        error = "Ese texto ya no existe."
    else:
        key = text.key
        # Atomic SQL guard so a concurrent recording upload cannot be cascade-deleted.
        res: CursorResult = await db.execute(  # type: ignore[assignment]
            delete(ProjectText).where(
                ProjectText.id == text_id,
                ProjectText.project_id == project_id,
                ~exists().where(Recording.text_id == ProjectText.id),
            )
        )
        await db.commit()
        if res.rowcount > 0:
            message = f"Se borró el texto {key}."
        elif await db.get(ProjectText, text_id) is None:
            error = "Ese texto ya no existe."
        else:
            error = "No se puede borrar: alguien ya lo grabó."
    return await render_manage(
        request, db, ctx, project, message=message, error=error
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
    project = await require_manage(db, project_id, user)
    try:
        project.language = parse_language(language)
    except ValueError as e:
        return await render_manage(request, db, ctx, project, error=str(e))
    await db.commit()
    return await render_manage(request, db, ctx, project, message="Idioma guardado.")


@router.post("/{project_id}/contact", response_class=HTMLResponse)
async def set_contact_htmx(
    project_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
    contact: Annotated[str | None, Form()] = None,
):
    project = await require_manage(db, project_id, user)
    contact = (contact or "").strip() or None
    if contact and len(contact) > 200:
        return await render_manage(
            request,
            db,
            ctx,
            project,
            error="El contacto pasa de 200 caracteres.",
        )
    project.contact = contact
    await db.commit()
    return await render_manage(request, db, ctx, project, message="Contacto guardado.")
