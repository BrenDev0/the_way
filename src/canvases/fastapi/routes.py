"""The canvases, for the desktop app's canvas window.

Every change answers with what it did (ChangeResponse) and is also published to the
canvas's stream, so the window that made it and any other showing the canvas apply it the
same way. The session is committed before publishing: a window that reloads on the event
must find the change already saved.
"""

import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request, status
from fastapi.responses import StreamingResponse

from src.core.events import sse
from src.core.events.domain import EventStreamUnavailable
from src.core.exceptions import ServiceUnavailableError
from src.projects.fastapi.dependencies import GetProject

from .. import config, events, generation, use_cases
from ..ops import Op
from ..tasks import enqueue
from .dependencies import CurrentUser, Events, Session, Store
from .schemas import (
    CanvasResponse,
    ChangeResponse,
    CreateCanvasRequest,
    DeleteResponse,
    EstimateResponse,
    GenerateResponse,
    NodesRequest,
    OpsRequest,
    SelectOutputRequest,
    SnapshotResponse,
    UpdateCanvasRequest,
)

router = APIRouter(tags=["canvases"])

EVENT_ID = re.compile(r"^\d+-\d+$")


@router.get("", response_model=list[CanvasResponse])
async def list_canvases_route(current_user: CurrentUser, store: Store) -> list[CanvasResponse]:
    return [CanvasResponse.from_domain(canvas) for canvas in await use_cases.list_canvases(store, current_user)]


@router.post("", response_model=CanvasResponse, status_code=status.HTTP_201_CREATED)
async def create_canvas_route(
    payload: CreateCanvasRequest, current_user: CurrentUser, store: Store, get_project_fn: GetProject
) -> CanvasResponse:
    canvas = await use_cases.create_canvas(
        store,
        current_user,
        project_id=payload.project_id,
        title=payload.title,
        style_prompt=payload.style_prompt,
        get_project_fn=get_project_fn,
    )
    return CanvasResponse.from_domain(canvas)


@router.get("/{canvas_id}", response_model=SnapshotResponse)
async def get_canvas_route(canvas_id: UUID, current_user: CurrentUser, store: Store) -> SnapshotResponse:
    canvas, graph = await use_cases.snapshot(store, current_user, canvas_id)
    return SnapshotResponse.from_domain(canvas, graph)


@router.patch("/{canvas_id}", response_model=ChangeResponse)
async def update_canvas_route(
    canvas_id: UUID,
    payload: UpdateCanvasRequest,
    current_user: CurrentUser,
    store: Store,
    session: Session,
    stream: Events,
) -> ChangeResponse:
    canvas, change = await use_cases.update_canvas(
        store, current_user, canvas_id, title=payload.title, style_prompt=payload.style_prompt
    )
    await session.commit()
    await events.publish(stream, canvas, change)
    return ChangeResponse.from_domain(canvas, change)


@router.delete("/{canvas_id}", response_model=DeleteResponse)
async def delete_canvas_route(canvas_id: UUID, current_user: CurrentUser, store: Store) -> DeleteResponse:
    return DeleteResponse(deleted=await use_cases.delete_canvas(store, current_user, canvas_id))


@router.post("/{canvas_id}/ops", response_model=ChangeResponse)
async def apply_ops_route(
    canvas_id: UUID,
    payload: OpsRequest,
    current_user: CurrentUser,
    store: Store,
    session: Session,
    stream: Events,
) -> ChangeResponse:
    """A batch of edits, applied whole or not at all: add, update, delete nodes; add and
    delete connections. An op may refer to a node an earlier op of the batch added."""
    batch: list[Op] = payload.ops
    canvas, change = await use_cases.apply_ops(store, current_user, canvas_id, batch)
    await session.commit()
    await events.publish(stream, canvas, change)
    return ChangeResponse.from_domain(canvas, change)


@router.post("/{canvas_id}/nodes/{node_id}/select-output", response_model=ChangeResponse)
async def select_output_route(
    canvas_id: UUID,
    node_id: UUID,
    payload: SelectOutputRequest,
    current_user: CurrentUser,
    store: Store,
    session: Session,
    stream: Events,
) -> ChangeResponse:
    canvas, change = await use_cases.select_output(store, current_user, canvas_id, node_id, payload.output_id)
    await session.commit()
    await events.publish(stream, canvas, change)
    return ChangeResponse.from_domain(canvas, change)


@router.post("/{canvas_id}/generate", response_model=GenerateResponse)
async def generate_route(
    canvas_id: UUID,
    payload: NodesRequest,
    current_user: CurrentUser,
    store: Store,
    session: Session,
    stream: Events,
) -> GenerateResponse:
    """Queues the nodes, all or none, and starts a job for each. Pressing Generate in the
    window is the user's consent; the agent's tool asks them first."""
    canvas, change, estimate = await generation.queue(store, current_user, canvas_id, payload.node_ids)
    await session.commit()
    await events.publish(stream, canvas, change)
    await enqueue(canvas.id, [node.id for node in change.nodes_upserted])
    return GenerateResponse(
        change=ChangeResponse.from_domain(canvas, change),
        estimate=EstimateResponse(
            nodes=estimate.nodes, total_usd=float(estimate.total_usd), unpriced=estimate.unpriced
        ),
    )


@router.post("/{canvas_id}/stop", response_model=ChangeResponse)
async def stop_route(
    canvas_id: UUID,
    payload: NodesRequest,
    current_user: CurrentUser,
    store: Store,
    session: Session,
    stream: Events,
) -> ChangeResponse:
    """Sets queued or generating nodes back to idle. fal cancels a job still in its queue;
    one it has started runs to its end, is billed, and its take is kept."""
    canvas, change = await generation.stop(store, current_user, canvas_id, payload.node_ids)
    await session.commit()
    await events.publish(stream, canvas, change)
    return ChangeResponse.from_domain(canvas, change)


@router.get("/{canvas_id}/events")
async def canvas_events_route(
    canvas_id: UUID,
    request: Request,
    current_user: CurrentUser,
    store: Store,
    session: Session,
    stream: Events,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """The canvas as it changes, as server-sent events: the snapshot first, then each
    change, with a keep-alive comment after 15 quiet seconds. Reconnect with Last-Event-ID
    to carry on from the last event received."""
    # where to read from is fixed before the snapshot is read, so nothing falls between them
    try:
        after = _resume_point(last_event_id) or await stream.last_id(events.topic(canvas_id))
    except EventStreamUnavailable as exc:
        raise ServiceUnavailableError("Canvas events are unavailable, try again", "events_unavailable") from exc
    canvas, graph = await use_cases.snapshot(store, current_user, canvas_id)
    # a stream can stay open for hours; it must not hold a database connection meanwhile
    await session.commit()

    body = SnapshotResponse.from_domain(canvas, graph).model_dump(mode="json", by_alias=True)
    return StreamingResponse(
        events.follow(
            stream,
            canvas.id,
            after,
            body,
            request.is_disconnected,
            config.KEEP_ALIVE_SECONDS,
            config.STREAM_MAX_SECONDS,
        ),
        media_type="text/event-stream",
        headers=sse.HEADERS,
    )


def _resume_point(last_event_id: str | None) -> str | None:
    """The Last-Event-ID a reconnecting client sent, if it is a real stream id."""
    return last_event_id if last_event_id and EVENT_ID.match(last_event_id) else None
