"""canvas node jobs: the fal job of a run, and the worker holding the node

Revision ID: d3f8b2c6a914
Revises: c9e4a1f7b263
Create Date: 2026-12-16 12:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d3f8b2c6a914"
down_revision: str | Sequence[str] | None = "c9e4a1f7b263"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("canvas_nodes", sa.Column("job", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("canvas_nodes", sa.Column("held_by", sa.Uuid(), nullable=True))
    op.add_column("canvas_nodes", sa.Column("held_until", sa.DateTime(timezone=True), nullable=True))
    # the sweep looks only at nodes generating: a small part of the table
    op.create_index(
        "ix_canvas_nodes_generating",
        "canvas_nodes",
        ["held_until"],
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )


def downgrade() -> None:
    op.drop_index("ix_canvas_nodes_generating", table_name="canvas_nodes")
    op.drop_column("canvas_nodes", "held_until")
    op.drop_column("canvas_nodes", "held_by")
    op.drop_column("canvas_nodes", "job")
