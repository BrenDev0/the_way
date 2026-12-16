"""Which worker holds a generating node, so one that stops is noticed and replaced.

A worker process takes a node before it works on it -- `held_by` its id, `held_until` a
short while ahead -- and keeps moving `held_until` on while it does. One that crashes or is
redeployed moves nothing, so its nodes come up for grabs once their time runs out, and the
sweep of any other worker (or of the same one, restarted) takes them over. Taking is a
single conditional UPDATE, so two workers never take one node.
"""

from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain import NodeStatus
from .models import CanvasNodeRow

# how long a hold lasts without being renewed; renewed every third of it
LEASE = timedelta(seconds=90)
# a queued node nobody has taken -- its job still waiting in the broker -- is left this long
# before a sweep runs it itself
UNCLAIMED_GRACE = timedelta(minutes=5)

_ACTIVE = (str(NodeStatus.QUEUED), str(NodeStatus.RUNNING))


async def take(session: AsyncSession, node_id: UUID, worker: UUID) -> bool:
    """Takes a queued node nobody holds. False when it is not queued any more, or held."""
    taken = await session.scalar(
        update(CanvasNodeRow)
        .where(
            CanvasNodeRow.id == node_id,
            CanvasNodeRow.status == str(NodeStatus.QUEUED),
            or_(CanvasNodeRow.held_until.is_(None), CanvasNodeRow.held_until < func.now()),
        )
        .values(held_by=worker, held_until=func.now() + LEASE)
        .returning(CanvasNodeRow.id)
    )
    return taken is not None


async def take_abandoned(session: AsyncSession, worker: UUID, limit: int = 20) -> list[tuple[UUID, UUID]]:
    """Takes nodes left generating by a worker that stopped: (canvas id, node id) each."""
    abandoned = (
        select(CanvasNodeRow.id)
        .where(
            CanvasNodeRow.status.in_(_ACTIVE),
            or_(
                CanvasNodeRow.held_until < func.now(),
                and_(CanvasNodeRow.held_until.is_(None), CanvasNodeRow.updated_at < func.now() - UNCLAIMED_GRACE),
            ),
        )
        .limit(limit)
        # another worker's sweep at the same moment takes other rows, not these
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    rows = await session.execute(
        update(CanvasNodeRow)
        .where(CanvasNodeRow.id.in_(abandoned))
        .values(held_by=worker, held_until=func.now() + LEASE)
        .returning(CanvasNodeRow.canvas_id, CanvasNodeRow.id)
    )
    return [(canvas_id, node_id) for canvas_id, node_id in rows.all()]


async def renew(session: AsyncSession, worker: UUID, node_ids: set[UUID]) -> None:
    """Moves the hold on for the nodes this worker is still working on."""
    if not node_ids:
        return
    await session.execute(
        update(CanvasNodeRow)
        .where(CanvasNodeRow.id.in_(node_ids), CanvasNodeRow.held_by == worker)
        .values(held_until=func.now() + LEASE)
    )


async def release(session: AsyncSession, node_id: UUID, worker: UUID) -> None:
    await session.execute(
        update(CanvasNodeRow)
        .where(CanvasNodeRow.id == node_id, CanvasNodeRow.held_by == worker)
        .values(held_by=None, held_until=None)
    )


async def keep_job(session: AsyncSession, node_id: UUID, job: dict[str, Any]) -> None:
    """Keeps the fal job on the node while it runs, for whoever may have to collect it."""
    await session.execute(
        update(CanvasNodeRow)
        .where(CanvasNodeRow.id == node_id, CanvasNodeRow.status == str(NodeStatus.RUNNING))
        .values(job=job)
    )
