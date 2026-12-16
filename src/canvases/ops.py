"""Edits to a canvas, as a batch: what the window sends when someone drags or types, and
what the agent's tools send when they build or rearrange a board.

`plan` works on the canvas as it is in memory and returns the Change -- nothing here touches
the database -- so every rule is checked before anything is saved, and a batch is applied
whole or not at all. An op may refer to a node an earlier op of the same batch added: a
scene's section, then the nodes inside it, then their connections, in one call.
"""

from collections.abc import Callable
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from pydantic import ValidationError as PydanticValidationError
from pydantic.alias_generators import to_camel

from src.core.exceptions import ValidationError

from . import config
from .domain import (
    GENERATOR_KINDS,
    MEDIA_KINDS,
    Change,
    Edge,
    EdgeRole,
    Graph,
    Node,
    NodeKind,
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, alias_generator=to_camel)


# --- what each kind of node holds, in its data --------------------------------------


class SectionData(_Model):
    title: str = Field(default="", max_length=config.MAX_TITLE_CHARS)
    # the block the scene belongs to, e.g. "BLOQUE 03 — Google Earth"
    block: str | None = Field(default=None, max_length=config.MAX_TITLE_CHARS)
    scene_number: int | None = Field(default=None, ge=0, le=10_000)
    # DRON, EN EL LUGAR, MAESTRA...
    shot_type: str | None = Field(default=None, max_length=100)
    voice_over: str | None = Field(default=None, max_length=config.MAX_TEXT_CHARS)
    # where the scene falls in the voice-over, e.g. "0:00-0:05"
    timecode: str | None = Field(default=None, max_length=40)


class AssetData(_Model):
    file_id: UUID
    name: str = Field(default="", max_length=255)
    media: Literal["image", "video", "audio"] = "image"


class ImageGenData(_Model):
    # empty: the canvas's default image model
    model: str = Field(default="", max_length=100)
    prompt: str = Field(default="", max_length=config.MAX_PROMPT_CHARS)
    resolution: Literal["1K", "2K", "4K"] = "1K"
    aspect: Literal["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"] = "16:9"
    count: int = Field(default=1, ge=1, le=config.MAX_IMAGES_PER_NODE)


class VideoGenData(_Model):
    model: str = Field(default="", max_length=100)
    prompt: str = Field(default="", max_length=config.MAX_PROMPT_CHARS)
    duration: int = Field(default=5, ge=config.MIN_VIDEO_SECONDS, le=config.MAX_VIDEO_SECONDS)
    aspect: Literal["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"] = "16:9"
    sound: bool = False


class NoteData(_Model):
    text: str = Field(default="", max_length=config.MAX_TEXT_CHARS)


DATA_MODELS: dict[NodeKind, type[_Model]] = {
    NodeKind.SECTION: SectionData,
    NodeKind.ASSET: AssetData,
    NodeKind.IMAGE_GEN: ImageGenData,
    NodeKind.VIDEO_GEN: VideoGenData,
    NodeKind.NOTE: NoteData,
}

DEFAULT_SIZES: dict[NodeKind, tuple[float, float]] = {
    NodeKind.SECTION: (320.0, 200.0),
    NodeKind.ASSET: (240.0, 160.0),
    NodeKind.IMAGE_GEN: (320.0, 220.0),
    NodeKind.VIDEO_GEN: (320.0, 220.0),
    NodeKind.NOTE: (240.0, 140.0),
}


# --- the ops ------------------------------------------------------------------------

Coordinate = Annotated[float, Field(ge=-config.MAX_COORDINATE, le=config.MAX_COORDINATE)]
Size = Annotated[float, Field(ge=config.MIN_SIZE, le=config.MAX_SIZE)]


class AddNode(_Model):
    op: Literal["add_node"]
    # the client may choose it, so it can draw the node before the server answers
    id: UUID | None = None
    kind: NodeKind
    section_id: UUID | None = None
    x: Coordinate = 0.0
    y: Coordinate = 0.0
    w: Size | None = None
    h: Size | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class UpdateNode(_Model):
    """Only the fields sent change. `data` is merged into what the node holds, so a prompt
    can change without resending the rest; sectionId null takes the node out of its section."""

    op: Literal["update_node"]
    id: UUID
    section_id: UUID | None = None
    x: Coordinate | None = None
    y: Coordinate | None = None
    w: Size | None = None
    h: Size | None = None
    data: dict[str, Any] | None = None


class DeleteNode(_Model):
    """Its connections go with it; the nodes in a section it was stay, out of any section."""

    op: Literal["delete_node"]
    id: UUID


class AddEdge(_Model):
    op: Literal["add_edge"]
    id: UUID | None = None
    source_id: UUID
    target_id: UUID
    role: EdgeRole = EdgeRole.REFERENCE


class DeleteEdge(_Model):
    op: Literal["delete_edge"]
    id: UUID


Op = Annotated[AddNode | UpdateNode | DeleteNode | AddEdge | DeleteEdge, Field(discriminator="op")]


class Batch(_Model):
    ops: list[Op] = Field(min_length=1, max_length=config.MAX_OPS_PER_BATCH)


def parse(ops: list[dict[str, Any]]) -> list[Op]:
    """The agent's tools hand ops in as plain dicts; the routes have pydantic do it."""
    try:
        return Batch.model_validate({"ops": ops}).ops
    except PydanticValidationError as exc:
        raise ValidationError(message=f"Invalid canvas edit: {_first_error(exc)}", code="canvas_op_invalid") from exc


def validate_data(kind: NodeKind, data: dict[str, Any]) -> dict[str, Any]:
    try:
        return DATA_MODELS[kind].model_validate(data).model_dump(mode="json", by_alias=True)
    except PydanticValidationError as exc:
        raise ValidationError(
            message=f"Invalid data for a {kind} node: {_first_error(exc)}", code="canvas_node_data_invalid"
        ) from exc


def _first_error(exc: PydanticValidationError) -> str:
    error = exc.errors()[0]
    where = ".".join(str(part) for part in error["loc"])
    return f"{where}: {error['msg']}" if where else error["msg"]


# --- applying them ------------------------------------------------------------------


def plan(graph: Graph, canvas_id: UUID, ops: list[Op], new_id: Callable[[], UUID] = uuid4) -> Change:
    """Applies the ops to a copy of the canvas and returns what changed, or raises
    ValidationError naming the first op that could not be applied."""
    nodes = {node.id: node for node in graph.nodes}
    edges = {edge.id: edge for edge in graph.edges}
    original_nodes, original_edges = set(nodes), set(edges)
    touched_nodes: set[UUID] = set()
    touched_edges: set[UUID] = set()

    def fail(index: int, message: str) -> ValidationError:
        return ValidationError(message=f"Edit {index + 1}: {message}", code="canvas_op_invalid")

    def section_of(index: int, section_id: UUID | None) -> UUID | None:
        if section_id is None:
            return None
        section = nodes.get(section_id)
        if section is None or section.kind != NodeKind.SECTION:
            raise fail(index, f"{section_id} is not a section on this canvas")
        return section_id

    def check_edge(index: int, edge: Edge) -> None:
        source, target = nodes.get(edge.source_id), nodes.get(edge.target_id)
        if source is None or target is None:
            raise fail(index, "a connection must join two nodes on this canvas")
        if source.id == target.id:
            raise fail(index, "a node cannot be connected to itself")
        if source.kind not in MEDIA_KINDS:
            raise fail(index, f"a {source.kind} node has no image or clip to pass on")
        if target.kind not in GENERATOR_KINDS:
            raise fail(index, f"a {target.kind} node does not take inputs")
        if edge.role != EdgeRole.REFERENCE and target.kind != NodeKind.VIDEO_GEN:
            raise fail(index, "only a video node has a start or end frame")
        if edge.role == EdgeRole.REFERENCE and target.kind == NodeKind.VIDEO_GEN:
            # the image-to-video endpoints take the frames, and nothing else
            raise fail(index, "a video node takes a start or end frame, not references")
        if edge.role != EdgeRole.REFERENCE and any(
            other.target_id == edge.target_id and other.role == edge.role and other.id != edge.id
            for other in edges.values()
        ):
            raise fail(index, f"that video node already has a {edge.role.replace('_', ' ')}")
        for other in edges.values():
            if (
                other.id != edge.id
                and (other.source_id, other.target_id, other.role) == (edge.source_id, edge.target_id, edge.role)
            ):
                raise fail(index, "those two nodes are already connected that way")

    for index, op in enumerate(ops):
        if isinstance(op, AddNode):
            node_id = op.id or new_id()
            if node_id in nodes:
                raise fail(index, f"a node {node_id} already exists")
            width, height = DEFAULT_SIZES[op.kind]
            nodes[node_id] = Node(
                id=node_id,
                canvas_id=canvas_id,
                kind=op.kind,
                section_id=section_of(index, op.section_id),
                x=op.x,
                y=op.y,
                w=op.w or width,
                h=op.h or height,
                data=_data(index, op.kind, op.data, fail),
            )
            touched_nodes.add(node_id)

        elif isinstance(op, UpdateNode):
            node = nodes.get(op.id)
            if node is None:
                raise fail(index, f"there is no node {op.id}")
            sent = op.model_fields_set
            changes: dict[str, Any] = {}
            if "section_id" in sent:
                changes["section_id"] = section_of(index, op.section_id)
                # a block's section holds scene sections; none may end up inside itself
                ancestor = changes["section_id"]
                while ancestor is not None:
                    if ancestor == node.id:
                        raise fail(index, "a section cannot sit inside itself")
                    ancestor = nodes[ancestor].section_id
            for name in ("x", "y", "w", "h"):
                value = getattr(op, name)
                if name in sent and value is not None:
                    changes[name] = value
            if op.data is not None:
                changes["data"] = _data(index, node.kind, {**node.data, **op.data}, fail)
            nodes[node.id] = _replace(node, changes)
            touched_nodes.add(node.id)

        elif isinstance(op, DeleteNode):
            if op.id not in nodes:
                raise fail(index, f"there is no node {op.id}")
            del nodes[op.id]
            touched_nodes.discard(op.id)
            for edge in [edge for edge in edges.values() if op.id in (edge.source_id, edge.target_id)]:
                del edges[edge.id]
                touched_edges.discard(edge.id)
            for child in [node for node in nodes.values() if node.section_id == op.id]:
                nodes[child.id] = _replace(child, {"section_id": None})
                touched_nodes.add(child.id)

        elif isinstance(op, AddEdge):
            edge_id = op.id or new_id()
            if edge_id in edges:
                raise fail(index, f"a connection {edge_id} already exists")
            edge = Edge(id=edge_id, canvas_id=canvas_id, source_id=op.source_id, target_id=op.target_id, role=op.role)
            check_edge(index, edge)
            edges[edge_id] = edge
            touched_edges.add(edge_id)

        elif isinstance(op, DeleteEdge):
            if op.id not in edges:
                raise fail(index, f"there is no connection {op.id}")
            del edges[op.id]
            touched_edges.discard(op.id)

    if len(nodes) > config.MAX_NODES_PER_CANVAS:
        raise ValidationError(
            message=f"A canvas holds at most {config.MAX_NODES_PER_CANVAS} nodes", code="canvas_too_large"
        )
    if len(edges) > config.MAX_EDGES_PER_CANVAS:
        raise ValidationError(
            message=f"A canvas holds at most {config.MAX_EDGES_PER_CANVAS} connections", code="canvas_too_large"
        )

    return Change(
        nodes_upserted=[nodes[node_id] for node_id in _in_order(touched_nodes, nodes)],
        nodes_deleted=sorted(original_nodes - set(nodes), key=str),
        edges_upserted=[edges[edge_id] for edge_id in _in_order(touched_edges, edges)],
        edges_deleted=sorted(original_edges - set(edges), key=str),
    )


def _data(index: int, kind: NodeKind, data: dict[str, Any], fail: Callable[[int, str], ValidationError]) -> dict:
    try:
        return validate_data(kind, data)
    except ValidationError as exc:
        raise fail(index, exc.message) from exc


def _replace(node: Node, changes: dict[str, Any]) -> Node:
    return Node(**{**node.__dict__, **changes})


def _in_order(touched: set[UUID], present: dict[UUID, Any]) -> list[UUID]:
    # the order they are on the canvas -- a section before the nodes added into it
    return [item_id for item_id in present if item_id in touched]
