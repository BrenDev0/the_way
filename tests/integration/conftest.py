import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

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
from src.core.settings.shared import settings

NEEDS_SERVICES = (
    "Integration tests need the local stack. Run `docker compose up -d`, then "
    "`set -a && . ./.env && set +a`, point DATABASE_URL at the_way_test (the suite drops "
    "the schema of the database it runs against), then `pytest tests/integration`."
)

INTEGRATION_DIR = Path(__file__).parent


def services_configured() -> bool:
    return settings.TASKIQ_BROKER_URL != "memory://"


def database_name() -> str:
    return make_url(settings.DATABASE_URL).database or ""


def refuse_unless_test_database() -> None:
    """The reset below drops the whole schema. Pointed at the dev database -- running the
    suite inside the api container, where DATABASE_URL is the real one -- it wiped every
    conversation, project and user. Only a database named for tests may be reset."""
    name = database_name()
    if not name.endswith("_test") and name != "test":
        pytest.exit(
            f"Refusing to run integration tests against database '{name}': they drop its "
            "schema. Point DATABASE_URL at a database whose name ends in _test "
            "(e.g. the_way_test).",
            returncode=2,
        )


def pytest_collection_modifyitems(config, items):
    if services_configured():
        return

    skip = pytest.mark.skip(reason=NEEDS_SERVICES)
    for item in items:
        if INTEGRATION_DIR in Path(str(item.path)).parents:
            item.add_marker(skip)


def build_engine():
    return create_async_engine(settings.DATABASE_URL, poolclass=NullPool)


@pytest.fixture(scope="session", autouse=True)
def schema():
    if not services_configured():
        yield
        return
    refuse_unless_test_database()

    async def reset():
        engine = build_engine()
        try:
            async with engine.begin() as connection:
                await connection.execute(text("DROP SCHEMA public CASCADE"))
                await connection.execute(text("CREATE SCHEMA public"))
                await connection.run_sync(Base.metadata.create_all)
        finally:
            await engine.dispose()

    asyncio.run(reset())
    yield


@pytest.fixture(scope="session")
def worker():
    if not services_configured():
        yield None
        return

    log = INTEGRATION_DIR / ".worker.log"
    handle = log.open("w", encoding="utf-8")

    process = subprocess.Popen(
        [sys.executable, "-u", "-m", "taskiq", "worker", "src.worker.main:broker", "--workers", "1"],
        env=os.environ.copy(),
        stdout=handle,
        stderr=subprocess.STDOUT,
    )

    def output() -> str:
        handle.flush()
        return log.read_text(encoding="utf-8")

    deadline = time.monotonic() + 60
    while "Listening started" not in output():
        if process.poll() is not None:
            raise RuntimeError(f"taskiq worker exited with {process.returncode}:\n{output()}")
        if time.monotonic() > deadline:
            process.kill()
            raise RuntimeError(f"taskiq worker never became ready:\n{output()}")
        time.sleep(0.2)

    try:
        yield process
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
        handle.close()


@pytest.fixture(autouse=True)
async def reset_rate_limits():
    """The limiter counts per address, and every test client is the same address: without
    this the logins of one test count against the next, and a block (15 minutes) outlives
    the test that caused it."""
    if not services_configured():
        yield
        return

    import redis.asyncio as redis

    client = redis.from_url(settings.REDIS_URL)
    try:
        async for key in client.scan_iter("rate_limit:*"):
            await client.delete(key)
    finally:
        await client.aclose()
    yield


@pytest.fixture(autouse=True)
async def dispose_shared_engine():
    """Production code opens sessions from the module-level engine. Each test gets
    its own event loop, so pooled connections must not survive between them."""
    yield
    from src.core.database.sqlalchemy.core import engine

    await engine.dispose()


@pytest.fixture
async def db_session():
    engine = build_engine()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            yield session
            await session.rollback()
    finally:
        await engine.dispose()


@pytest.fixture
async def cache():
    from src.core.cache.redis.adapter import RedisCacheStore

    store = RedisCacheStore(settings.REDIS_URL)
    yield store
    await store.close_connection()


@pytest.fixture
async def task_broker(worker):
    from src.core.tasks.broker import broker

    await broker.startup()
    yield broker
    await broker.shutdown()
