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


@router.get("/projects", response_class=HTMLResponse)
async def projects_page(
    request: Request,
    ctx: RuntimeContext = Depends(get_default_context),
) -> HTMLResponse:
    """Projects the logged-in user manages, records or reviews."""
    return ctx.templates_front.TemplateResponse(
        request=request,
        name="projects/page.html",
        context={"title": "Proyectos", "hx_url": request.url_for("projects_htmx")},
    )


@router.get("/projects/{project_id}", response_class=HTMLResponse)
async def project_page(
    project_id: int,
    request: Request,
    ctx: RuntimeContext = Depends(get_default_context),
) -> HTMLResponse:
    """One project; what it shows depends on the user's role."""
    return ctx.templates_front.TemplateResponse(
        request=request,
        name="projects/page.html",
        context={
            "title": "Proyecto",
            "hx_url": request.url_for("project_htmx", project_id=project_id),
        },
    )
