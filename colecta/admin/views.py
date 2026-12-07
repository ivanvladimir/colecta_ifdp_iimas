import asyncio

# Views list fields by column name; starlette-admin accepts that, but annotates
# `fields` as BaseField instances only.
# mypy: disable-error-code="list-item"
import dataclasses
from typing import Any

from pydantic import ValidationError
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette_admin import PasswordField
from starlette_admin.contrib.sqla import Admin, ModelView
from starlette_admin.exceptions import FormValidationError
from starlette_admin.helpers import on_commit

from ..core.security import get_password_hash
from ..models.user import User
from ..schemas.user import UserCreate


class DataclassModelView(ModelView):
    """
    ModelView for the app's `MappedAsDataclass` models.

    starlette-admin builds new rows with `self.model()`, but dataclass models
    require their non-defaulted fields as constructor arguments. This builds the
    instance from the form data instead; everything else follows the stock
    `ModelView.create` (async sessions only, as the app uses an async engine).

    Fields should be listed explicitly, so relationships don't need views of
    their own, and fields filled by a `default_factory` (uuid, created_at) kept
    out of the create form so the factory runs.
    """

    def _new_instance(self, data: dict[str, Any]) -> Any:
        kwargs = {}
        for field in dataclasses.fields(self.model):
            if not field.init:
                continue
            if field.name in data:
                kwargs[field.name] = data[field.name]
            elif (
                field.default is dataclasses.MISSING
                and field.default_factory is dataclasses.MISSING
            ):
                kwargs[field.name] = None
        obj = self.model(**kwargs)
        # A relationship defaulted to None (e.g. a many-to-one) would null its foreign
        # key on flush, overriding the id set from the form; leave it unset.
        state = inspect(obj)
        for rel in state.mapper.relationships:
            if rel.key in state.dict and state.dict[rel.key] is None:
                del state.dict[rel.key]
        return obj

    async def create(self, request: Request, data: dict[str, Any]) -> Any:
        session: AsyncSession = request.state.session
        try:
            data = await self._arrange_data(request, data)
            await self.validate(request, data)
            async with session.begin_nested():
                obj = await self._populate_obj(request, self._new_instance(data), data)
                await self._emit_before_create(request, data, obj)
                session.add(obj)
                await session.flush()
            await session.refresh(obj, self._refresh_attr_names(request))
            await self._emit_after_create(request, obj)
            on_commit(request, lambda: self._emit_after_create_committed(request, obj))
            return obj
        except Exception as e:
            return await self.handle_exception(request, e)


class UserView(DataclassModelView):
    fields = [
        "id",
        "name",
        "username",
        "email",
        PasswordField(
            "password",
            label="Contraseña",
            help_text="Al editar, dejar vacío para conservar la actual.",
            exclude_from_list=True,
            exclude_from_detail=True,
            exclude_from_export=True,
            exclude_from_import=True,
        ),
        "role",
        "institution",
        "description",
        "is_verified",
        "is_deleted",
        "uuid",
        "created_at",
    ]
    exclude_fields_from_create = ["id", "uuid", "created_at"]
    exclude_fields_from_edit = ["id", "uuid", "created_at"]
    searchable_fields = ["name", "username", "email", "institution"]

    def can_delete(self, request: Request) -> bool:
        """Soft-delete via `is_deleted`: hard-deleting users breaks FKs."""
        return False

    async def _validate_user_fields(
        self,
        request: Request,
        data: dict[str, Any],
        obj: Any,
        *,
        require_password: bool,
    ) -> None:
        password = data.get("password") or ""
        if require_password and not password:
            raise FormValidationError({"password": "La contraseña es obligatoria."})
        name = (data.get("name") or "").strip()
        username = (data.get("username") or "").strip()
        email = (data.get("email") or "").strip()
        try:
            UserCreate(
                name=name,
                username=username,
                email=email,
                # Placeholder passes validation when editing without changing password.
                password=password or "Valid1!a",
            )
        except ValidationError as e:
            raise FormValidationError(
                {str(err["loc"][0]): err["msg"] for err in e.errors()}
            ) from e

        obj.name = name
        obj.username = username
        obj.email = email

        session: AsyncSession = request.state.session
        errors: dict[str | int, Any] = {}
        current_id = getattr(obj, "id", None)
        with session.no_autoflush:
            for field, col, val, msg in (
                (
                    "username",
                    User.username,
                    username,
                    "Ese nombre de usuario ya está en uso.",
                ),
                ("email", User.email, email, "Ese correo ya está en uso."),
            ):
                q = select(User.id).where(col == val)
                if current_id is not None:
                    q = q.where(User.id != current_id)
                if await session.scalar(q) is not None:
                    errors[field] = msg
        if errors:
            raise FormValidationError(errors)

    async def before_create(
        self, request: Request, data: dict[str, Any], obj: Any
    ) -> None:
        await self._validate_user_fields(request, data, obj, require_password=True)
        obj.hashed_password = await asyncio.to_thread(
            get_password_hash, data["password"]
        )

    async def before_edit(
        self, request: Request, data: dict[str, Any], obj: Any
    ) -> None:
        await self._validate_user_fields(request, data, obj, require_password=False)
        if data.get("password"):
            obj.hashed_password = await asyncio.to_thread(
                get_password_hash, data["password"]
            )


def register_admin_views(admin: Admin) -> None:
    """Register every model managed from the admin interface."""
    admin.add_view(UserView(User, icon="fa fa-users", menu_label="Usuarios"))
