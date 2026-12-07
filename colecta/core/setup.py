import os
import sys
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import _AsyncGeneratorContextManager, asynccontextmanager
from typing import Any

import anyio
import fastapi
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from fastapi.staticfiles import StaticFiles
from fastapi_tailwind import tailwind

from ..api.dependencies import get_current_admin
from ..models import *  # noqa: F403
from .config import EnvironmentOption, Settings
from .db.database import async_engine as engine
from .db.database_sync import create_schema


# -------------- application --------------
def lifespan_factory(
    settings: Settings, create_tables_on_start: bool = True
) -> Callable[[FastAPI], _AsyncGeneratorContextManager[Any]]:
    """Factory to create a lifespan async context manager for a FastAPI app."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator:
        app.state.start_time = time.monotonic()  # for /health uptime

        if create_tables_on_start:
            # Same as the CLI's init_db: a fresh DB is stamped at the newest
            # migration, so later `alembic upgrade` runs don't recreate tables.
            async with engine.begin() as conn:
                await conn.run_sync(create_schema)

        watch = "--reload" in sys.argv
        out_css = settings.STATIC_DIR_PATH / "output.css"
        target = out_css if watch else out_css.with_name(f".output.{os.getpid()}.css")
        proc = tailwind.compile(
            target,
            tailwind_stylesheet_path=settings.APP_ROOT_PATH / "resources" / "input.css",
            watch=watch,
        )
        if not watch:
            await anyio.to_thread.run_sync(proc.wait)
            if target.is_file():
                os.replace(target, out_css)

        try:
            yield
        finally:
            if proc.poll() is None:
                proc.terminate()
                await anyio.to_thread.run_sync(proc.wait)

    return lifespan


def create_application(
    api_router: APIRouter,
    front_router: APIRouter,
    settings: Settings,
    create_tables_on_start: bool = True,
    lifespan: Callable[[FastAPI], _AsyncGeneratorContextManager[Any]] | None = None,
    **kwargs: Any,
) -> FastAPI:
    """The FastAPI app with routes, static files, middleware and, outside
    production, API docs (admin-only unless ENVIRONMENT is local)."""
    kwargs.update(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        root_path=settings.ROOT_PATH,
        description=settings.APP_DESCRIPTION,
        contact={"name": settings.CONTACT_NAME, "email": settings.CONTACT_EMAIL},
        license_info={"name": settings.LICENSE_NAME},
        # Served by docs_router below, so they can be protected
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    if lifespan is None:
        lifespan = lifespan_factory(
            settings, create_tables_on_start=create_tables_on_start
        )

    application = FastAPI(lifespan=lifespan, **kwargs)
    application.state.start_time = time.monotonic()
    if settings.FORCE_HTTPS:

        @application.middleware("http")
        async def force_https_urls(request: Request, call_next):
            if request.headers.get("x-forwarded-proto") == "https":
                request.scope["scheme"] = "https"
            return await call_next(request)

    application.include_router(api_router)
    application.include_router(front_router)
    application.mount(
        "/static", StaticFiles(directory=settings.STATIC_DIR_PATH), name="static"
    )

    if settings.ENVIRONMENT != EnvironmentOption.PRODUCTION:
        docs_router = APIRouter()
        if settings.ENVIRONMENT != EnvironmentOption.LOCAL:
            docs_router = APIRouter(dependencies=[Depends(get_current_admin)])

        @docs_router.get("/docs", include_in_schema=False)
        async def get_swagger_documentation() -> fastapi.responses.HTMLResponse:
            return get_swagger_ui_html(openapi_url="/openapi.json", title="docs")

        @docs_router.get("/redoc", include_in_schema=False)
        async def get_redoc_documentation() -> fastapi.responses.HTMLResponse:
            return get_redoc_html(openapi_url="/openapi.json", title="docs")

        @docs_router.get("/openapi.json", include_in_schema=False)
        async def openapi() -> dict[str, Any]:
            return get_openapi(
                title=application.title,
                version=application.version,
                routes=application.routes,
            )

        application.include_router(docs_router)

    return application
