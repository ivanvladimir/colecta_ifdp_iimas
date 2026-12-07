"""A database created at server startup is stamped at the newest migration,
so a later `alembic upgrade head` doesn't try to recreate its tables."""

import asyncio
import sqlite3
import sys

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from colecta.asgi import create_app
from colecta.core.db.database import async_engine
from colecta.core.db.database_sync import ALEMBIC_INI, create_schema, get_db_ctx
from colecta.models import Project


def test_startup_schema_is_stamped_at_head(tmp_path):
    db = tmp_path / "fresh.db"

    async def startup():  # what the app's lifespan runs
        engine = create_async_engine(f"sqlite+aiosqlite:///{db}")
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        await engine.dispose()

    asyncio.run(startup())
    head = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
    stamped = sqlite3.connect(db).execute("select version_num from alembic_version")
    assert [r[0] for r in stamped] == [head]


def test_sqlite_foreign_keys_enabled():
    with pytest.raises(IntegrityError):
        with get_db_ctx() as session:
            session.add(Project(name="Orphan", owner_id=999999))

    async def check_async():
        async with async_engine.connect() as conn:
            return (await conn.execute(text("PRAGMA foreign_keys"))).scalar_one()

    assert asyncio.run(check_async()) == 1


def test_lifespan_startup_with_short_argv(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["colecta"])
    with TestClient(create_app()) as client:
        r = client.get("/api/v1/health")
        assert r.status_code == 200
