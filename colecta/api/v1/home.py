from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from ...core.dependencies.paths import RuntimeContext, get_default_context
from ...utils.markdown import markdown_page
from ..dependencies import get_current_user

router = APIRouter(tags=["home"])


@router.post("/home", response_class=HTMLResponse)
async def home_htmx(
    ctx: RuntimeContext = Depends(get_default_context),
    current_user: dict = Depends(get_current_user),
) -> HTMLResponse:
    """HTMX endpoint: the logged-in home page (content/main_protected.md)."""
    _, html = markdown_page("main_protected", ctx.content_dir)
    return HTMLResponse(f'<article class="prose max-w-none">{html}</article>')
