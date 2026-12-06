from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.db.database import async_get_db
from ..core.exceptions.http_exceptions import (
    ForbiddenException,
    UnauthorizedException,
)
from ..core.security import TokenType, get_active_user, oauth2_scheme, verify_token


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(async_get_db)],
) -> dict[str, Any]:
    token_data = await verify_token(token, TokenType.ACCESS, db)
    if token_data is None:
        raise UnauthorizedException("User not authenticated.")

    user = await get_active_user(db, token_data.username_or_email)
    if user:
        return user

    raise UnauthorizedException("User not authenticated.")


async def get_current_admin(
    current_user: Annotated[dict, Depends(get_current_user)],
) -> dict:
    if not current_user["role"] == "admin":
        raise ForbiddenException("You do not have enough privileges.")

    return current_user


async def get_current_manager(
    current_user: Annotated[dict, Depends(get_current_user)],
) -> dict:
    """Project manager or admin: allowed to create projects."""
    if current_user["role"] not in ("project_manager", "admin"):
        raise ForbiddenException("You do not have enough privileges.")

    return current_user
