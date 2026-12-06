from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.db.database import async_get_db
from ...core.dependencies.paths import RuntimeContext, get_default_context
from ..dependencies import get_current_user
from .projects import project_summaries

router = APIRouter(tags=["home"])


@router.post("/home", response_class=HTMLResponse)
async def home_htmx(
    request: Request,
    db: Annotated[AsyncSession, Depends(async_get_db)],
    ctx: RuntimeContext = Depends(get_default_context),
    current_user: dict = Depends(get_current_user),
) -> HTMLResponse:
    """HTMX endpoint: the logged-in home, the next thing to do for each role."""
    return ctx.templates_api.TemplateResponse(
        request=request,
        name="home.html",
        context={"user": current_user, **await project_summaries(db, current_user)},
    )
