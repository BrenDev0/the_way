"""What can be done to a canvas. Only its owner sees or changes it.

Every change locks the canvas, applies, and moves its revision on by one, so the changes to
one canvas form a single line the windows can follow. The callers commit, then publish
(events.publish) -- never the other way round.
"""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from src.core.exceptions import NotFoundError, ValidationError
from src.projects.ports import GetProjectFn
from src.projects.use_cases.common import project_not_found

from . import config, ops
from .domain import Canvas, CanvasCreate, Change, Graph, NodeKind
from .ports import CanvasStore, Owner


def canvas_not_found() -> NotFoundError:
    return NotFoundError(message="Canvas not found", code="canvas_not_found")


def _title(title: str) -> str:
    cleaned = title.strip()
    if not cleaned or len(cleaned) > config.MAX_TITLE_CHARS:
        raise ValidationError(
            message=f"A canvas title must be 1 to {config.MAX_TITLE_CHARS} characters", code="canvas_title_invalid"
        )
    return cleaned


def _style(style_prompt: str) -> str:
    cleaned = style_prompt.strip()
    if len(cleaned) > config.MAX_STYLE_PROMPT_CHARS:
        raise ValidationError(
            message=f"A style is at most {config.MAX_STYLE_PROMPT_CHARS} characters", code="canvas_style_invalid"
        )
    return cleaned


async def create_canvas(
    store: CanvasStore,
    user: Owner,
    project_id: UUID,
    title: str,
    get_project_fn: GetProjectFn,
    style_prompt: str = "",
) -> Canvas:
    # its files go into the project, so it must be one the user may write to as their own
    project = await get_project_fn(project_id, user.organization_id)
    if project is None or project.owner_id != user.id:
        raise project_not_found()
    return await store.create_canvas(
        CanvasCreate(
            organization_id=user.organization_id,
            owner_id=user.id,
            project_id=project.id,
            title=_title(title),
            style_prompt=_style(style_prompt),
        )
    )


async def list_canvases(store: CanvasStore, user: Owner) -> Sequence[Canvas]:
    return await store.list_canvases(user.id)


async def get_canvas(store: CanvasStore, user: Owner, canvas_id: UUID) -> Canvas:
    canvas = await store.get_canvas(canvas_id, user.id)
    if canvas is None:
        raise canvas_not_found()
    return canvas


async def snapshot(store: CanvasStore, user: Owner, canvas_id: UUID) -> tuple[Canvas, Graph]:
    canvas = await get_canvas(store, user, canvas_id)
    return canvas, await store.load_graph(canvas.id)


async def delete_canvas(store: CanvasStore, user: Owner, canvas_id: UUID) -> bool:
    """The board goes; the files it made stay in the project."""
    canvas = await get_canvas(store, user, canvas_id)
    return await store.delete_canvas(canvas.id)


async def update_canvas(
    store: CanvasStore,
    user: Owner,
    canvas_id: UUID,
    title: str | None = None,
    style_prompt: str | None = None,
) -> tuple[Canvas, Change]:
    await get_canvas(store, user, canvas_id)
    changes: dict[str, Any] = {}
    if title is not None:
        changes["title"] = _title(title)
    if style_prompt is not None:
        changes["style_prompt"] = _style(style_prompt)
    canvas = await store.lock_canvas(canvas_id)
    if not changes:
        return canvas, Change()
    canvas = await store.update_canvas(canvas_id, {**changes, "revision": canvas.revision + 1})
    return canvas, Change(canvas_changed=True)


async def apply_ops(
    store: CanvasStore, user: Owner, canvas_id: UUID, batch: list[ops.Op]
) -> tuple[Canvas, Change]:
    """Applies a batch whole, or raises and changes nothing."""
    await get_canvas(store, user, canvas_id)
    canvas = await store.lock_canvas(canvas_id)
    graph = await store.load_graph(canvas_id)
    change = ops.plan(graph, canvas_id, batch)
    if change.empty():
        return canvas, change

    # an asset node shows a file of the canvas's own project, never someone else's
    wanted = {UUID(str(node.data["fileId"])) for node in change.nodes_upserted if node.kind == NodeKind.ASSET}
    missing = wanted - await store.existing_files(canvas.project_id, wanted)
    if missing:
        raise ValidationError(
            message=f"The file {sorted(missing, key=str)[0]} is not in this canvas's project",
            code="canvas_file_not_found",
        )

    await store.save_change(canvas_id, change)
    canvas = await store.update_canvas(canvas_id, {"revision": canvas.revision + 1})
    return canvas, change


async def select_output(
    store: CanvasStore, user: Owner, canvas_id: UUID, node_id: UUID, output_id: UUID
) -> tuple[Canvas, Change]:
    """Makes one of a node's takes the one shown and passed on."""
    await get_canvas(store, user, canvas_id)
    canvas = await store.lock_canvas(canvas_id)
    graph = await store.load_graph(canvas_id)
    if not any(node.id == node_id for node in graph.nodes):
        raise NotFoundError(message="Node not found", code="canvas_node_not_found")
    if not any(output.id == output_id and output.node_id == node_id for output in graph.outputs):
        raise NotFoundError(message="That take is not this node's", code="canvas_output_not_found")
    node = await store.update_node(node_id, {"selected_output_id": output_id})
    assert node is not None
    canvas = await store.update_canvas(canvas_id, {"revision": canvas.revision + 1})
    return canvas, Change(nodes_upserted=[node])
