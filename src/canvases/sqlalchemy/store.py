"""CanvasStore on the database, over one session."""

from collections.abc import Collection, Iterable, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.exceptions import NotFoundError, ValidationError
from src.projects.sqlalchemy.models import FileRow

from ..domain import (
    Canvas,
    CanvasCreate,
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
from .models import CanvasEdgeRow, CanvasNodeRow, CanvasOutputRow, CanvasRow

UPDATABLE_CANVAS_FIELDS = frozenset({"title", "style_prompt", "revision"})
UPDATABLE_NODE_FIELDS = frozenset({"status", "error", "selected_output_id", "job"})
# asyncpg takes at most 32767 parameters a statement; a node row has about a dozen
CHUNK = 500


def canvas_not_found() -> NotFoundError:
    return NotFoundError(message="Canvas not found", code="canvas_not_found")


class SqlCanvasStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_canvas(self, canvas: CanvasCreate) -> Canvas:
        row = CanvasRow(
            organization_id=canvas.organization_id,
            owner_id=canvas.owner_id,
            project_id=canvas.project_id,
            title=canvas.title,
            style_prompt=canvas.style_prompt,
            revision=0,
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return _canvas(row)

    async def list_canvases(self, owner_id: UUID) -> Sequence[Canvas]:
        rows = await self._session.scalars(
            select(CanvasRow).where(CanvasRow.owner_id == owner_id).order_by(CanvasRow.updated_at.desc())
        )
        return [_canvas(row) for row in rows]

    async def get_canvas(self, canvas_id: UUID, owner_id: UUID) -> Canvas | None:
        row = await self._session.scalar(
            select(CanvasRow).where(CanvasRow.id == canvas_id, CanvasRow.owner_id == owner_id)
        )
        return _canvas(row) if row else None

    async def find_canvas(self, canvas_id: UUID) -> Canvas | None:
        row = await self._session.scalar(
            select(CanvasRow).where(CanvasRow.id == canvas_id).execution_options(populate_existing=True)
        )
        return _canvas(row) if row else None

    async def lock_canvas(self, canvas_id: UUID) -> Canvas:
        row = await self._session.scalar(
            select(CanvasRow).where(CanvasRow.id == canvas_id).with_for_update().execution_options(populate_existing=True)
        )
        if row is None:
            raise canvas_not_found()
        return _canvas(row)

    async def update_canvas(self, canvas_id: UUID, changes: dict[str, Any]) -> Canvas:
        unknown = set(changes) - UPDATABLE_CANVAS_FIELDS
        if unknown:
            raise ValidationError(message=f"Cannot update: {', '.join(sorted(unknown))}", code="canvas_update_invalid")
        row = await self._session.scalar(
            update(CanvasRow)
            .where(CanvasRow.id == canvas_id)
            .values(**changes, updated_at=func.now())
            .returning(CanvasRow)
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise canvas_not_found()
        return _canvas(row)

    async def delete_canvas(self, canvas_id: UUID) -> bool:
        result = await self._session.execute(delete(CanvasRow).where(CanvasRow.id == canvas_id))
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def load_graph(self, canvas_id: UUID) -> Graph:
        nodes = await self._session.scalars(
            select(CanvasNodeRow).where(CanvasNodeRow.canvas_id == canvas_id).order_by(CanvasNodeRow.created_at)
        )
        edges = await self._session.scalars(
            select(CanvasEdgeRow).where(CanvasEdgeRow.canvas_id == canvas_id).order_by(CanvasEdgeRow.created_at)
        )
        outputs = await self._session.scalars(
            select(CanvasOutputRow)
            .join(CanvasNodeRow, CanvasNodeRow.id == CanvasOutputRow.node_id)
            .where(CanvasNodeRow.canvas_id == canvas_id)
            .order_by(CanvasOutputRow.created_at)
        )
        return Graph(
            nodes=[_node(row) for row in nodes],
            edges=[_edge(row) for row in edges],
            outputs=[_output(row) for row in outputs],
        )

    async def save_change(self, canvas_id: UUID, change: Change) -> None:
        session = self._session
        if change.edges_deleted:
            await session.execute(
                delete(CanvasEdgeRow).where(
                    CanvasEdgeRow.canvas_id == canvas_id, CanvasEdgeRow.id.in_(change.edges_deleted)
                )
            )
        if change.nodes_deleted:
            await session.execute(
                delete(CanvasNodeRow).where(
                    CanvasNodeRow.canvas_id == canvas_id, CanvasNodeRow.id.in_(change.nodes_deleted)
                )
            )
        for nodes in _chunks(change.nodes_upserted):
            await self._upsert_nodes(canvas_id, nodes)
        for edges in _chunks(change.edges_upserted):
            await self._upsert_edges(canvas_id, edges)
        for output in change.outputs_added:
            await self.add_output(output)

    async def _upsert_nodes(self, canvas_id: UUID, nodes: list[Node]) -> None:
        values = [
            {
                "id": node.id,
                "canvas_id": canvas_id,
                "kind": str(node.kind),
                "section_id": node.section_id,
                "x": node.x,
                "y": node.y,
                "w": node.w,
                "h": node.h,
                "data": node.data,
                "status": str(node.status),
                "error": node.error,
                "selected_output_id": node.selected_output_id,
            }
            for node in nodes
        ]
        statement = insert(CanvasNodeRow).values(values)
        columns = ("section_id", "x", "y", "w", "h", "data", "status", "error", "selected_output_id")
        upsert = statement.on_conflict_do_update(
            index_elements=[CanvasNodeRow.id],
            set_={name: statement.excluded[name] for name in columns} | {"updated_at": func.now()},
            # an id from another canvas is never taken over
            where=CanvasNodeRow.canvas_id == statement.excluded.canvas_id,
        ).returning(CanvasNodeRow.id)
        saved = set((await self._session.scalars(upsert)).all())
        _refuse_foreign(node.id for node in nodes if node.id not in saved)

    async def _upsert_edges(self, canvas_id: UUID, edges: list[Edge]) -> None:
        values = [
            {
                "id": edge.id,
                "canvas_id": canvas_id,
                "source_id": edge.source_id,
                "target_id": edge.target_id,
                "role": str(edge.role),
            }
            for edge in edges
        ]
        statement = insert(CanvasEdgeRow).values(values)
        upsert = statement.on_conflict_do_update(
            index_elements=[CanvasEdgeRow.id],
            set_={"role": statement.excluded.role, "updated_at": func.now()},
            where=CanvasEdgeRow.canvas_id == statement.excluded.canvas_id,
        ).returning(CanvasEdgeRow.id)
        saved = set((await self._session.scalars(upsert)).all())
        _refuse_foreign(edge.id for edge in edges if edge.id not in saved)

    async def update_node(self, node_id: UUID, changes: dict[str, Any]) -> Node | None:
        unknown = set(changes) - UPDATABLE_NODE_FIELDS
        if unknown:
            raise ValidationError(message=f"Cannot update: {', '.join(sorted(unknown))}", code="canvas_update_invalid")
        values = {name: str(value) if isinstance(value, NodeStatus) else value for name, value in changes.items()}
        row = await self._session.scalar(
            update(CanvasNodeRow)
            .where(CanvasNodeRow.id == node_id)
            .values(**values, updated_at=func.now())
            .returning(CanvasNodeRow)
            .execution_options(populate_existing=True)
        )
        return _node(row) if row else None

    async def add_output(self, output: Output) -> None:
        self._session.add(
            CanvasOutputRow(
                id=output.id,
                node_id=output.node_id,
                file_id=output.file_id,
                thumb_file_id=output.thumb_file_id,
                kind=str(output.kind),
                model=output.model,
                prompt=output.prompt,
                params=output.params,
                cost_usd=output.cost_usd,
                created_at=output.created_at,
            )
        )
        await self._session.flush()

    async def existing_files(self, project_id: UUID, file_ids: Collection[UUID]) -> set[UUID]:
        if not file_ids:
            return set()
        found = await self._session.scalars(
            select(FileRow.id).where(FileRow.project_id == project_id, FileRow.id.in_(list(file_ids)))
        )
        return set(found.all())


def _chunks[T](items: list[T]) -> Iterable[list[T]]:
    for start in range(0, len(items), CHUNK):
        yield items[start : start + CHUNK]


def _refuse_foreign(ids: Iterable[UUID]) -> None:
    taken = list(ids)
    if taken:
        raise ValidationError(message=f"The id {taken[0]} is already used elsewhere", code="canvas_id_taken")


def _canvas(row: CanvasRow) -> Canvas:
    return Canvas(
        id=row.id,
        organization_id=row.organization_id,
        owner_id=row.owner_id,
        project_id=row.project_id,
        title=row.title,
        style_prompt=row.style_prompt,
        revision=row.revision,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _node(row: CanvasNodeRow) -> Node:
    return Node(
        id=row.id,
        canvas_id=row.canvas_id,
        kind=NodeKind(row.kind),
        section_id=row.section_id,
        x=row.x,
        y=row.y,
        w=row.w,
        h=row.h,
        data=dict(row.data or {}),
        status=NodeStatus(row.status),
        error=row.error,
        selected_output_id=row.selected_output_id,
        job=dict(row.job) if row.job else None,
    )


def _edge(row: CanvasEdgeRow) -> Edge:
    return Edge(
        id=row.id,
        canvas_id=row.canvas_id,
        source_id=row.source_id,
        target_id=row.target_id,
        role=EdgeRole(row.role),
    )


def _output(row: CanvasOutputRow) -> Output:
    return Output(
        id=row.id,
        node_id=row.node_id,
        file_id=row.file_id,
        thumb_file_id=row.thumb_file_id,
        kind=OutputKind(row.kind),
        model=row.model,
        prompt=row.prompt,
        params=dict(row.params or {}),
        cost_usd=row.cost_usd,
        created_at=row.created_at,
    )
