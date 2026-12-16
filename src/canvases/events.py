"""What a canvas tells the windows showing it, as it happens.

Every change lands on the canvas's stream; GET /canvases/{id}/events relays it as
server-sent events:

  snapshot   the whole canvas, sent first on every connection (no id: it is not a stream
             entry, and must not move the client's resume point)
  changed    one batch's effect, with the canvas's revision after it: nodes and connections
             added or changed, the ids of those deleted, takes added, and the canvas itself
             when its title or style changed

A client that sees a revision jump by more than one reloads the snapshot.
"""

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from uuid import UUID

from src.core.events import sse
from src.core.events.domain import EventStreamUnavailable
from src.core.events.ports import EventStream

from .domain import Canvas, Change
from .fastapi.schemas import ChangeResponse


def topic(canvas_id: UUID) -> str:
    return f"canvas:{canvas_id}"


async def publish(stream: EventStream, canvas: Canvas, change: Change) -> None:
    """Best-effort: the change is saved either way, and a window that reconnects is handed
    the snapshot. Publish only after the change is committed, or a window that reloads on
    the event could read the canvas before it."""
    if change.empty():
        return
    body = ChangeResponse.from_domain(canvas, change).model_dump(mode="json", by_alias=True)
    try:
        await stream.publish(topic(canvas.id), "changed", body)
    except EventStreamUnavailable:
        return


async def follow(
    stream: EventStream,
    canvas_id: UUID,
    after: str,
    snapshot: dict[str, Any],
    disconnected: Callable[[], Awaitable[bool]],
    keep_alive_seconds: float,
    max_seconds: float,
) -> AsyncIterator[str]:
    """One window's stream: the snapshot, then everything published after `after` -- which
    the caller takes before reading the snapshot, so nothing falls between them. It ends
    after max_seconds, and the client reconnects with Last-Event-ID."""
    deadline = time.monotonic() + max_seconds
    yield sse.frame("snapshot", snapshot)
    while time.monotonic() < deadline and not await disconnected():
        try:
            events = await stream.read(topic(canvas_id), after, int(keep_alive_seconds * 1000))
        except EventStreamUnavailable:
            return
        if not events:
            yield sse.KEEP_ALIVE
            continue
        for event in events:
            after = event.id
            yield sse.frame(event.type, event.data, event.id)
