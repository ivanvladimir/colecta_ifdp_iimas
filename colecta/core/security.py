import asyncio
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import bcrypt
import jwt
from fastapi.security import OAuth2PasswordBearer
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.user import User
from .config import settings
from .db.token_blacklist import TokenBlacklist
from .schemas import TokenData

# =============================================================================
# Configuration
# =============================================================================

SECRET_KEY: SecretStr = settings.SECRET_KEY
ALGORITHM: str = settings.ALGORITHM
ACCESS_TOKEN_EXPIRE_MINUTES: int = settings.ACCESS_TOKEN_EXPIRE_MINUTES
REFRESH_TOKEN_EXPIRE_DAYS: int = settings.REFRESH_TOKEN_EXPIRE_DAYS

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


# =============================================================================
# Enums
# =============================================================================


class TokenType(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"


# =============================================================================
# Password Utilities
# =============================================================================


MAX_PASSWORD_BYTES = 72


def verify_password(plain_password: str, hashed_password: str) -> bool:
    raw = plain_password.encode()
    if len(raw) > MAX_PASSWORD_BYTES:
        return False
    return bcrypt.checkpw(raw, hashed_password.encode())


def get_password_hash(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


# =============================================================================
# Authentication
# =============================================================================


async def get_user(db: AsyncSession, *criteria) -> dict[str, Any] | None:
    """The user's columns as a dict (what templates and routes use), or None."""
    row = (await db.execute(select(User.__table__).where(*criteria))).mappings().first()
    return dict(row) if row else None


async def get_active_user(
    db: AsyncSession, username_or_email: str
) -> dict[str, Any] | None:
    """A verified, not deleted user, by email if the name has an @ (usernames
    can't), else by username."""
    column = User.email if "@" in username_or_email else User.username
    return await get_user(
        db,
        column == username_or_email,
        User.is_deleted.is_(False),
        User.is_verified.is_(True),
    )


async def authenticate_user(
    username_or_email: str, password: str, db: AsyncSession
) -> dict[str, Any] | None:
    db_user = await get_active_user(db, username_or_email.strip())

    # bcrypt takes ~0.25 s and releases the GIL: a thread keeps requests running.
    if not db_user or not await asyncio.to_thread(
        verify_password, password, db_user["hashed_password"]
    ):
        return None
    return db_user


# =============================================================================
# JWT Token Creation
# =============================================================================


def _create_token(
    data: dict[str, Any], token_type: TokenType, expires_delta: timedelta | None = None
) -> str:
    to_encode = data.copy()

    if expires_delta:
        expire = datetime.now(UTC) + expires_delta
    else:
        default_deltas = {
            TokenType.ACCESS: timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
            TokenType.REFRESH: timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
        }
        if token_type not in default_deltas:
            raise ValueError(
                f"Token type '{token_type}' requires explicit expires_delta"
            )
        expire = datetime.now(UTC) + default_deltas[token_type]

    to_encode.update(
        {
            "exp": expire,
            "token_type": token_type,
        }
    )

    return jwt.encode(to_encode, SECRET_KEY.get_secret_value(), algorithm=ALGORITHM)


async def create_access_token(
    data: dict[str, Any], expires_delta: timedelta | None = None
) -> str:
    return _create_token(data, TokenType.ACCESS, expires_delta)


async def create_refresh_token(
    data: dict[str, Any], expires_delta: timedelta | None = None
) -> str:
    return _create_token(data, TokenType.REFRESH, expires_delta)


# =============================================================================
# JWT Token Verification
# =============================================================================


async def verify_token(
    token: str, expected_token_type: TokenType, db: AsyncSession
) -> TokenData | None:
    """Verify an HTTP auth token. Checks the DB blacklist."""
    try:
        payload = jwt.decode(
            token, SECRET_KEY.get_secret_value(), algorithms=[ALGORITHM]
        )
    except jwt.InvalidTokenError:
        return None

    sub = payload.get("sub")
    if (
        payload.get("token_type") != expected_token_type
        or not isinstance(sub, str)
        or not sub
    ):
        return None
    if await _is_blacklisted(db, token):
        return None
    return TokenData(username_or_email=sub)


async def blacklist_token(token: str, db: AsyncSession) -> None:
    """Revoke a still-valid token until it expires (e.g. on logout)."""
    try:
        payload = jwt.decode(
            token, SECRET_KEY.get_secret_value(), algorithms=[ALGORITHM]
        )
    except jwt.InvalidTokenError:
        return  # forged or expired: nothing to revoke
    # Naive UTC both ways: SQLite drops the timezone when storing.
    now = datetime.now(UTC).replace(tzinfo=None)
    # Expired tokens fail jwt.decode anyway: drop their rows so the table
    # only holds what can still be used.
    await db.execute(delete(TokenBlacklist).where(TokenBlacklist.expires_at < now))
    if not await _is_blacklisted(db, token):
        db.add(
            TokenBlacklist(
                token=token,
                expires_at=datetime.fromtimestamp(payload["exp"], UTC).replace(
                    tzinfo=None
                ),
            )
        )
    await db.commit()


async def _is_blacklisted(db: AsyncSession, token: str) -> bool:
    return (
        await db.scalar(select(TokenBlacklist.id).where(TokenBlacklist.token == token))
        is not None
    )
