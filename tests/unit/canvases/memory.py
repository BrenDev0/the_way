"""An in-memory canvas store and the users and projects the canvas tests share."""

from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from src.canvases.domain import Canvas, CanvasCreate, Change, Graph, Node, Output
from src.projects.domain import Project
from src.users.domain import Role, User

NOW = datetime(2026, 12, 16, tzinfo=UTC)


class MemoryCanvasStore:
    def __init__(self) -> None:
        self.canvases: dict[UUID, Canvas] = {}
        self.graphs: dict[UUID, Graph] = {}
        self.files: dict[UUID, set[UUID]] = {}
        self.locked: list[UUID] = []

    async def create_canvas(self, canvas: CanvasCreate) -> Canvas:
        made = Canvas(id=uuid4(), revision=0, created_at=NOW, updated_at=NOW, **canvas.__dict__)
        self.canvases[made.id] = made
        self.graphs[made.id] = Graph()
        return made

    async def list_canvases(self, owner_id: UUID) -> Sequence[Canvas]:
        return [canvas for canvas in self.canvases.values() if canvas.owner_id == owner_id]

    async def get_canvas(self, canvas_id: UUID, owner_id: UUID) -> Canvas | None:
        canvas = self.canvases.get(canvas_id)
        return canvas if canvas and canvas.owner_id == owner_id else None

    async def find_canvas(self, canvas_id: UUID) -> Canvas | None:
        return self.canvases.get(canvas_id)

    async def lock_canvas(self, canvas_id: UUID) -> Canvas:
        self.locked.append(canvas_id)
        return self.canvases[canvas_id]

    async def update_canvas(self, canvas_id: UUID, changes: dict[str, Any]) -> Canvas:
        self.canvases[canvas_id] = replace(self.canvases[canvas_id], **changes)
        return self.canvases[canvas_id]

    async def delete_canvas(self, canvas_id: UUID) -> bool:
        return self.canvases.pop(canvas_id, None) is not None

    async def load_graph(self, canvas_id: UUID) -> Graph:
        graph = self.graphs[canvas_id]
        return Graph(nodes=list(graph.nodes), edges=list(graph.edges), outputs=list(graph.outputs))

    async def save_change(self, canvas_id: UUID, change: Change) -> None:
        graph = self.graphs[canvas_id]
        nodes = {node.id: node for node in graph.nodes if node.id not in change.nodes_deleted}
        nodes.update({node.id: node for node in change.nodes_upserted})
        edges = {edge.id: edge for edge in graph.edges if edge.id not in change.edges_deleted}
        edges.update({edge.id: edge for edge in change.edges_upserted})
        self.graphs[canvas_id] = Graph(nodes=list(nodes.values()), edges=list(edges.values()), outputs=graph.outputs)

    async def update_node(self, node_id: UUID, changes: dict[str, Any]) -> Node | None:
        for graph in self.graphs.values():
            for index, node in enumerate(graph.nodes):
                if node.id == node_id:
                    graph.nodes[index] = replace(node, **changes)
                    return graph.nodes[index]
        return None

    async def add_output(self, output: Output) -> None:
        for graph in self.graphs.values():
            if any(node.id == output.node_id for node in graph.nodes):
                graph.outputs.append(output)

    async def existing_files(self, project_id: UUID, file_ids: Collection[UUID]) -> set[UUID]:
        return set(file_ids) & self.files.get(project_id, set())


def make_user(organization_id: UUID | None = None) -> User:
    return User(
        id=uuid4(),
        organization_id=organization_id or uuid4(),
        encrypted_email="x",
        email_hash="x",
        password_hash="x",
        role=Role.MEMBER,
        created_at=NOW,
    )


def project_lookup(*projects: Project):
    async def get_project_fn(project_id: UUID, organization_id: UUID) -> Project | None:
        return next((p for p in projects if p.id == project_id and p.organization_id == organization_id), None)

    return get_project_fn


def project_of(user: User) -> Project:
    return Project(id=uuid4(), organization_id=user.organization_id, owner_id=user.id, name="GRE",
                   created_at=NOW, updated_at=NOW)
