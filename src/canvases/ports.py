from collections.abc import Awaitable, Callable, Collection, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from .domain import Canvas, CanvasCreate, Change, Graph, Node, Output


class Owner(Protocol):
    """Whose canvases: a signed-in user, or the user an agent's run acts for."""

    @property
    def id(self) -> UUID: ...

    @property
    def organization_id(self) -> UUID: ...


class CanvasStore(Protocol):
    """Everything the canvas use cases read and write. The database implements it
    (sqlalchemy/store.py); the unit tests implement it with dicts."""

    async def create_canvas(self, canvas: CanvasCreate) -> Canvas: ...

    async def list_canvases(self, owner_id: UUID) -> Sequence[Canvas]: ...

    async def get_canvas(self, canvas_id: UUID, owner_id: UUID) -> Canvas | None: ...

    async def find_canvas(self, canvas_id: UUID) -> Canvas | None:
        """Whoever's it is: only for the worker, running a node its owner queued."""
        ...

    async def lock_canvas(self, canvas_id: UUID) -> Canvas:
        """The canvas, locked until the transaction ends, so two batches on one canvas are
        applied one after the other and each gets its own revision."""
        ...

    async def update_canvas(self, canvas_id: UUID, changes: dict[str, Any]) -> Canvas: ...

    async def delete_canvas(self, canvas_id: UUID) -> bool: ...

    async def load_graph(self, canvas_id: UUID) -> Graph: ...

    async def save_change(self, canvas_id: UUID, change: Change) -> None: ...

    async def update_node(self, node_id: UUID, changes: dict[str, Any]) -> Node | None: ...

    async def add_output(self, output: Output) -> None: ...

    async def existing_files(self, project_id: UUID, file_ids: Collection[UUID]) -> set[UUID]:
        """Which of these files are in the project: an asset node may only show its own."""
        ...


@dataclass(frozen=True)
class CanvasAccess:
    """How the agent's canvas tools reach canvases. Each call works in a transaction of its
    own, committed when `session` closes -- a turn commits only at its end, minutes later,
    and the user must see the board change now -- then publishes what it did, and hands
    the nodes it queued to the worker."""

    session: Callable[[], AbstractAsyncContextManager[CanvasStore]]
    publish: Callable[[Canvas, Change], Awaitable[None]]
    enqueue: Callable[[UUID, list[UUID]], Awaitable[None]]
