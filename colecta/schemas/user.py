import re
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    model_validator,
)

from ..core.types import UserRole

# Requires at least 8 characters with at least one lowercase letter, one
# uppercase letter, one digit, and one special character. pydantic-core's
# `pattern=` constraint runs on the Rust `regex` crate, which does not support
# lookaround, so this is enforced via an AfterValidator using Python's `re`
# instead of Field(pattern=...).
_PASSWORD_RE = re.compile(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^a-zA-Z0-9]).{8,}$")
_PASSWORD_ERROR = (
    "Password must be at least 8 characters long and include at least one "
    "lowercase letter, one uppercase letter, one digit, and one special "
    "character."
)


def _check_password_strength(value: str | None) -> str | None:
    if value is not None:
        if len(value.encode()) > 72:
            raise ValueError("Password must be at most 72 bytes long.")
        if not _PASSWORD_RE.match(value):
            raise ValueError(_PASSWORD_ERROR)
    return value


class UserBase(BaseModel):
    name: Annotated[str, Field(min_length=2, max_length=30, examples=["User Userson"])]
    username: Annotated[
        str,
        Field(
            min_length=2, max_length=20, pattern=r"^[a-z0-9]+$", examples=["userson"]
        ),
    ]
    email: Annotated[EmailStr, Field(examples=["user.userson@example.com"])]
    role: Annotated[UserRole, Field(default=UserRole.user)]
    institution: Annotated[str | None, Field(default=None)]
    description: Annotated[str | None, Field(default=None)]
    is_verified: bool = False


class UserCreate(UserBase):
    model_config = ConfigDict(extra="ignore")
    password: Annotated[
        str,
        AfterValidator(_check_password_strength),
        Field(examples=["Str1ngst!"]),
    ]

    @model_validator(mode="after")
    def force_user_role(self) -> "UserCreate":
        """Security: Always set role to 'user' on creation."""
        self.role = UserRole.user
        return self


class UserCreateInternal(UserBase):
    hashed_password: str | None = None
    profile_image_url: str | None = None


class UserProfileUpdate(BaseModel):
    """Self-service update for a user's own 'normal' profile info.

    Excludes username (access tokens carry it), role, password and
    is_verified: none of those are safe for users to change on themselves.
    """

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=2, max_length=30, examples=["User Userson"])]
    email: Annotated[EmailStr, Field(examples=["user.userson@example.com"])]
    institution: Annotated[str | None, Field(default=None, max_length=200)]
    description: Annotated[str | None, Field(default=None, max_length=1000)]
    profile_image_url: Annotated[str | None, Field(default=None, max_length=500)]
