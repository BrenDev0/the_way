"""CanvasAccess on the database, for the agent's tools."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from src.core.database.sqlalchemy.core import async_session_factory
from src.core.events.ports import EventStream

from .. import events, tasks
from ..domain import Canvas, Change
from ..ports import CanvasAccess, CanvasStore
from .store import SqlCanvasStore


@asynccontextmanager
async def _session() -> AsyncIterator[CanvasStore]:
    async with async_session_factory() as session:
        yield SqlCanvasStore(session)
        await session.commit()


def sql_canvas_access(stream: EventStream) -> CanvasAccess:
    async def publish(canvas: Canvas, change: Change) -> None:
        await events.publish(stream, canvas, change)

    return CanvasAccess(session=_session, publish=publish, enqueue=tasks.enqueue)
