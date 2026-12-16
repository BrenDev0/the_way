from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID


class NodeKind(StrEnum):
    # a scene row or a block heading: the label the team writes at the start of each row
    SECTION = "section"
    # a file put on the board: a reference photo, a typography PNG, a clip, a voice-over
    ASSET = "asset"
    IMAGE_GEN = "image_gen"
    VIDEO_GEN = "video_gen"
    NOTE = "note"


# The nodes whose result another node can take as an input.
MEDIA_KINDS = frozenset({NodeKind.ASSET, NodeKind.IMAGE_GEN, NodeKind.VIDEO_GEN})
# The nodes that make something, from the inputs connected to them.
GENERATOR_KINDS = frozenset({NodeKind.IMAGE_GEN, NodeKind.VIDEO_GEN})


class NodeStatus(StrEnum):
    IDLE = "idle"
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class EdgeRole(StrEnum):
    # an image the generation looks at: a place, a character, a style, a typography
    REFERENCE = "reference"
    # the image a clip starts from, and the one it ends on
    START_FRAME = "start_frame"
    END_FRAME = "end_frame"


class OutputKind(StrEnum):
    IMAGE = "image"
    VIDEO = "video"


@dataclass
class Canvas:
    id: UUID
    organization_id: UUID
    owner_id: UUID
    # where its generated files are saved, as ordinary project files
    project_id: UUID
    title: str
    # the visual direction added to every generation's prompt
    style_prompt: str
    # +1 on every change: a client that sees one missing reloads the snapshot
    revision: int
    created_at: datetime
    updated_at: datetime


@dataclass
class CanvasCreate:
    organization_id: UUID
    owner_id: UUID
    project_id: UUID
    title: str
    style_prompt: str = ""


@dataclass
class Node:
    id: UUID
    canvas_id: UUID
    kind: NodeKind
    # the section node it sits in, if any
    section_id: UUID | None
    x: float
    y: float
    w: float
    h: float
    # by kind, as ops.py validates it: what the client and the agent read and write
    data: dict[str, Any]
    status: NodeStatus = NodeStatus.IDLE
    error: str | None = None
    # the take that is shown, and that nodes downstream use
    selected_output_id: UUID | None = None
    # the fal job of a run under way (fal's URLs for it): kept so that, should the worker
    # stop, the one that takes the node over collects it instead of paying for it again
    job: dict[str, Any] | None = None


@dataclass
class Edge:
    id: UUID
    canvas_id: UUID
    source_id: UUID
    target_id: UUID
    role: EdgeRole


@dataclass
class Output:
    """One take a generator made: every generation adds one, none is overwritten."""

    id: UUID
    node_id: UUID
    file_id: UUID
    thumb_file_id: UUID | None
    kind: OutputKind
    model: str
    prompt: str
    params: dict[str, Any]
    cost_usd: Decimal | None
    created_at: datetime


@dataclass
class Graph:
    """Everything on a canvas."""

    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    outputs: list[Output] = field(default_factory=list)


@dataclass
class Change:
    """What one batch did to a canvas: saved together, and told to watchers as one event."""

    nodes_upserted: list[Node] = field(default_factory=list)
    nodes_deleted: list[UUID] = field(default_factory=list)
    edges_upserted: list[Edge] = field(default_factory=list)
    edges_deleted: list[UUID] = field(default_factory=list)
    outputs_added: list[Output] = field(default_factory=list)
    # the canvas itself changed: its title or style
    canvas_changed: bool = False

    def empty(self) -> bool:
        return not (
            self.nodes_upserted
            or self.nodes_deleted
            or self.edges_upserted
            or self.edges_deleted
            or self.outputs_added
            or self.canvas_changed
        )
