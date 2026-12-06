"""A database created at server startup is stamped at the newest migration,
so a later `alembic upgrade head` doesn't try to recreate its tables."""

import asyncio
import sqlite3

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.ext.asyncio import create_async_engine

from colecta.core.db.database_sync import ALEMBIC_INI, create_schema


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
