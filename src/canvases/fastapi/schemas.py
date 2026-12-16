from datetime import datetime
from typing import Any, Self
from uuid import UUID

from pydantic import ConfigDict, Field

from src.fastapi.schemas import ApiBaseModel

from .. import config
from ..domain import (
    Canvas,
    Change,
    Edge,
    EdgeRole,
    Graph,
    Node,
    NodeKind,
    NodeStatus,
    Output,
    OutputKind,
)
from ..ops import Op


class _Model(ApiBaseModel):
    # titles, prompts and notes may be short or empty
    model_config = ConfigDict(str_min_length=0)


# --- requests -----------------------------------------------------------------------


class CreateCanvasRequest(_Model):
    project_id: UUID
    title: str = Field(min_length=1, max_length=config.MAX_TITLE_CHARS)
    style_prompt: str = Field(default="", max_length=config.MAX_STYLE_PROMPT_CHARS)


class UpdateCanvasRequest(_Model):
    title: str | None = Field(default=None, min_length=1, max_length=config.MAX_TITLE_CHARS)
    style_prompt: str | None = Field(default=None, max_length=config.MAX_STYLE_PROMPT_CHARS)


class OpsRequest(_Model):
    ops: list[Op] = Field(min_length=1, max_length=config.MAX_OPS_PER_BATCH)


class NodesRequest(_Model):
    node_ids: list[UUID] = Field(min_length=1, max_length=config.MAX_NODES_PER_CANVAS)


class SelectOutputRequest(_Model):
    output_id: UUID


# --- responses ----------------------------------------------------------------------


class CanvasResponse(_Model):
    id: UUID
    project_id: UUID
    title: str
    style_prompt: str
    revision: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, canvas: Canvas) -> Self:
        return cls(
            id=canvas.id,
            project_id=canvas.project_id,
            title=canvas.title,
            style_prompt=canvas.style_prompt,
            revision=canvas.revision,
            created_at=canvas.created_at,
            updated_at=canvas.updated_at,
        )


class NodeResponse(_Model):
    id: UUID
    kind: NodeKind
    section_id: UUID | None
    x: float
    y: float
    w: float
    h: float
    data: dict[str, Any]
    status: NodeStatus
    error: str | None
    selected_output_id: UUID | None

    @classmethod
    def from_domain(cls, node: Node) -> Self:
        return cls(
            id=node.id,
            kind=node.kind,
            section_id=node.section_id,
            x=node.x,
            y=node.y,
            w=node.w,
            h=node.h,
            data=node.data,
            status=node.status,
            error=node.error,
            selected_output_id=node.selected_output_id,
        )


class EdgeResponse(_Model):
    id: UUID
    source_id: UUID
    target_id: UUID
    role: EdgeRole

    @classmethod
    def from_domain(cls, edge: Edge) -> Self:
        return cls(id=edge.id, source_id=edge.source_id, target_id=edge.target_id, role=edge.role)


class OutputResponse(_Model):
    id: UUID
    node_id: UUID
    file_id: UUID
    thumb_file_id: UUID | None
    kind: OutputKind
    model: str
    prompt: str
    params: dict[str, Any]
    cost_usd: float | None
    created_at: datetime

    @classmethod
    def from_domain(cls, output: Output) -> Self:
        return cls(
            id=output.id,
            node_id=output.node_id,
            file_id=output.file_id,
            thumb_file_id=output.thumb_file_id,
            kind=output.kind,
            model=output.model,
            prompt=output.prompt,
            params=output.params,
            cost_usd=float(output.cost_usd) if output.cost_usd is not None else None,
            created_at=output.created_at,
        )


class SnapshotResponse(_Model):
    canvas: CanvasResponse
    nodes: list[NodeResponse]
    edges: list[EdgeResponse]
    outputs: list[OutputResponse]

    @classmethod
    def from_domain(cls, canvas: Canvas, graph: Graph) -> Self:
        return cls(
            canvas=CanvasResponse.from_domain(canvas),
            nodes=[NodeResponse.from_domain(node) for node in graph.nodes],
            edges=[EdgeResponse.from_domain(edge) for edge in graph.edges],
            outputs=[OutputResponse.from_domain(output) for output in graph.outputs],
        )


class ChangeResponse(_Model):
    """One batch's effect -- the answer to POST .../ops and the payload of the stream's
    `changed` event, so a client applies both the same way."""

    revision: int
    canvas: CanvasResponse | None = None
    nodes: list[NodeResponse] = Field(default_factory=list)
    deleted_nodes: list[UUID] = Field(default_factory=list)
    edges: list[EdgeResponse] = Field(default_factory=list)
    deleted_edges: list[UUID] = Field(default_factory=list)
    outputs: list[OutputResponse] = Field(default_factory=list)

    @classmethod
    def from_domain(cls, canvas: Canvas, change: Change) -> Self:
        return cls(
            revision=canvas.revision,
            canvas=CanvasResponse.from_domain(canvas) if change.canvas_changed else None,
            nodes=[NodeResponse.from_domain(node) for node in change.nodes_upserted],
            deleted_nodes=change.nodes_deleted,
            edges=[EdgeResponse.from_domain(edge) for edge in change.edges_upserted],
            deleted_edges=change.edges_deleted,
            outputs=[OutputResponse.from_domain(output) for output in change.outputs_added],
        )


class EstimateResponse(_Model):
    nodes: int
    # the nodes whose model has a known list price, in US dollars
    total_usd: float
    # nodes left out of the total: their model's price is only known after it runs
    unpriced: int


class GenerateResponse(_Model):
    change: ChangeResponse
    estimate: EstimateResponse


class DeleteResponse(_Model):
    deleted: bool
