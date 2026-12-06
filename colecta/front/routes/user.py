from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from ...core.dependencies.paths import (
    RuntimeContext,
    get_default_context,
)
from ...utils.markdown import markdown_page

router = APIRouter(tags=["main"])


@router.get("/", response_class=HTMLResponse)
async def main(
    request: Request,
    ctx: RuntimeContext = Depends(get_default_context),  # Single injection
) -> HTMLResponse:
    """Principal"""
    md, notlogged_content = markdown_page("main_notlogged", ctx.content_dir)

    context = {
        "notlogged_content": notlogged_content,
        "metadata": md.Meta,
        "active_page": md.Meta.get("active_page", [None])[0],
        "active_menu": md.Meta.get("active_menu", [None])[0],
    }

    return ctx.templates_front.TemplateResponse(
        request=request,
        name="user/main.html",
        context=context,
    )


@router.get("/profile", response_class=HTMLResponse)
async def profile_page(
    request: Request,
    ctx: RuntimeContext = Depends(get_default_context),  # Single injection
) -> HTMLResponse:
    """Profile page: view and edit your own account info."""
    return ctx.templates_front.TemplateResponse(
        request=request,
        name="user/profile.html",
        context={
            "active_page": "profile",
            "active_menu": None,
        },
    )
