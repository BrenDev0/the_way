import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

import src.api_keys.sqlalchemy
import src.background.sqlalchemy
import src.canvases.sqlalchemy
import src.conversations.sqlalchemy
import src.documents.sqlalchemy
import src.invitations.sqlalchemy
import src.organizations.sqlalchemy
import src.preferences.sqlalchemy
import src.projects.sqlalchemy
import src.sessions.sqlalchemy
import src.skills.sqlalchemy
import src.staff.sqlalchemy
import src.users.sqlalchemy  # noqa: F401
from src.core.database.sqlalchemy.models import Base
from src.core.settings.migrate import settings

config = context.config
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)

# Handed a connection, this is the app migrating on start (src/core/database/migrations.py):
# it runs on that connection, and leaves the app's logging as it is -- fileConfig would
# switch off every logger already set up, uvicorn's included.
provided: Connection | None = config.attributes.get("connection")

if config.config_file_name is not None and provided is None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    if provided is not None:
        do_run_migrations(provided)
        return
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
