from fastapi import APIRouter

from .health import router as health_router
from .home import router as home_router
from .login import router as login_router
from .profile import router as profile_router
from .projects import router as projects_router

router = APIRouter(prefix="/v1")
router.include_router(health_router)
router.include_router(login_router)
router.include_router(profile_router)
router.include_router(projects_router)
router.include_router(home_router)
