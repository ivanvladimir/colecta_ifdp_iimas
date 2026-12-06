from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.db.database import async_get_db
from ..core.exceptions.http_exceptions import (
    ForbiddenException,
    UnauthorizedException,
)
from ..core.security import TokenType, oauth2_scheme, verify_token
from ..crud.users import crud_users


async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(async_get_db)],
) -> dict[str, Any]:
    token_data = await verify_token(token, TokenType.ACCESS, db)
    if token_data is None:
        raise UnauthorizedException("User not authenticated.")

    if "@" in token_data.username_or_email:
        user = await crud_users.get(
            db=db,
            email=token_data.username_or_email,
            is_deleted=False,
            is_verified=True,
        )
    else:
        user = await crud_users.get(
            db=db,
            username=token_data.username_or_email,
            is_deleted=False,
            is_verified=True,
        )

    if user:
        return user

    raise UnauthorizedException("User not authenticated.")


async def get_current_admin(
    current_user: Annotated[dict, Depends(get_current_user)],
) -> dict:
    if not current_user["role"] == "admin":
        raise ForbiddenException("You do not have enough privileges.")

    return current_user


async def get_current_editor(
    current_editor: Annotated[dict, Depends(get_current_user)],
) -> dict:
    if not current_editor["role"] == "editor":
        raise ForbiddenException("You do not have enough privileges.")

    return current_editor


async def get_current_editor_or_admin(
    current_user: Annotated[dict, Depends(get_current_user)],
) -> dict:
    """Editor or admin: allowed to create/modify/delete content."""
    if current_user["role"] not in ("editor", "admin"):
        raise ForbiddenException("You do not have enough privileges.")

    return current_user


async def get_current_viewer(
    current_user: Annotated[dict, Depends(get_current_user)],
) -> dict:
    """Editor, admin or observer: allowed to view/list/download content."""
    if current_user["role"] not in ("editor", "admin", "observer"):
        raise ForbiddenException("You do not have enough privileges.")

    return current_user
