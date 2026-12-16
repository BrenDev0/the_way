import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.sqlalchemy.models import Base, IDMixin, TimestampMixin


class CanvasRow(Base, IDMixin, TimestampMixin):
    __tablename__ = "canvases"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # its files are that project's: a canvas whose project is deleted goes with it
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    style_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")


class CanvasNodeRow(Base, IDMixin, TimestampMixin):
    __tablename__ = "canvas_nodes"
    # what the sweep for abandoned runs looks through (sqlalchemy/leases.py)
    __table_args__ = (
        Index("ix_canvas_nodes_generating", "held_until", postgresql_where=text("status IN ('queued', 'running')")),
    )

    canvas_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("canvases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # a deleted section leaves its nodes where they are, out of any section
    section_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("canvas_nodes.id", ondelete="SET NULL"), nullable=True
    )
    x: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    y: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    w: Mapped[float] = mapped_column(Float, nullable=False)
    h: Mapped[float] = mapped_column(Float, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="idle", server_default="idle")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # no foreign key: outputs reference their node, and the two would delete each other
    selected_output_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    # the fal job of the run under way, and the worker holding the node (sqlalchemy/leases.py)
    job: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    held_by: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    held_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CanvasEdgeRow(Base, IDMixin, TimestampMixin):
    __tablename__ = "canvas_edges"
    __table_args__ = (UniqueConstraint("source_id", "target_id", "role", name="uq_canvas_edge"),)

    canvas_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("canvases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("canvas_nodes.id", ondelete="CASCADE"), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("canvas_nodes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)


class CanvasOutputRow(Base, IDMixin, TimestampMixin):
    __tablename__ = "canvas_outputs"

    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("canvas_nodes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # the take stays on the board while its file exists; deleting the file removes the take
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_files.id", ondelete="CASCADE"), nullable=False)
    thumb_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project_files.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)


Index("ix_canvas_edges_source", CanvasEdgeRow.source_id)
