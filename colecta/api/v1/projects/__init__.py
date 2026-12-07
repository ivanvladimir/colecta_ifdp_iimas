"""Projects: managers upload texts and pick members, users record each text,
reviewers approve or reject the recordings. HTMX fragments, like profile.py."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from .common import Ctx, CurrentUser, Db, check_access, project_summaries, render_list
from .manage import render_manage
from .manage import router as manage_router
from .record import render_record
from .record import router as record_router
from .review import render_review
from .review import router as review_router

__all__ = ["project_summaries", "router"]

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_class=HTMLResponse)
async def projects_htmx(request: Request, db: Db, ctx: Ctx, user: CurrentUser):
    return await render_list(request, db, ctx, user)


router.include_router(manage_router)
router.include_router(record_router)
router.include_router(review_router)


@router.post("/{project_id}", response_class=HTMLResponse)
async def project_htmx(
    project_id: int,
    request: Request,
    db: Db,
    ctx: Ctx,
    user: CurrentUser,
):
    project, access = await check_access(db, project_id, user)
    if access == "manage":
        return await render_manage(request, db, ctx, project)
    if access == "record":
        return await render_record(request, db, ctx, user, project)
    return await render_review(request, db, ctx, project)
