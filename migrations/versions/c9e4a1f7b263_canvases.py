"""canvases

Video canvases: the board, its nodes, the connections between them, and every take a node
has made.

Revision ID: c9e4a1f7b263
Revises: b7e2a4d9c351
Create Date: 2026-12-16 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c9e4a1f7b263'
down_revision: str | Sequence[str] | None = 'b7e2a4d9c351'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    ]


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'canvases',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('owner_id', sa.Uuid(), nullable=False),
        sa.Column('project_id', sa.Uuid(), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('style_prompt', sa.Text(), server_default='', nullable=False),
        sa.Column('revision', sa.BigInteger(), server_default='0', nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_canvases_organization_id', 'canvases', ['organization_id'])
    op.create_index('ix_canvases_owner_id', 'canvases', ['owner_id'])
    op.create_index('ix_canvases_project_id', 'canvases', ['project_id'])

    op.create_table(
        'canvas_nodes',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('canvas_id', sa.Uuid(), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('section_id', sa.Uuid(), nullable=True),
        sa.Column('x', sa.Float(), nullable=False),
        sa.Column('y', sa.Float(), nullable=False),
        sa.Column('w', sa.Float(), nullable=False),
        sa.Column('h', sa.Float(), nullable=False),
        sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('status', sa.String(length=16), server_default='idle', nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('selected_output_id', sa.Uuid(), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(['canvas_id'], ['canvases.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['section_id'], ['canvas_nodes.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_canvas_nodes_canvas_id', 'canvas_nodes', ['canvas_id'])

    op.create_table(
        'canvas_edges',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('canvas_id', sa.Uuid(), nullable=False),
        sa.Column('source_id', sa.Uuid(), nullable=False),
        sa.Column('target_id', sa.Uuid(), nullable=False),
        sa.Column('role', sa.String(length=16), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(['canvas_id'], ['canvases.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_id'], ['canvas_nodes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['target_id'], ['canvas_nodes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_id', 'target_id', 'role', name='uq_canvas_edge'),
    )
    op.create_index('ix_canvas_edges_canvas_id', 'canvas_edges', ['canvas_id'])
    op.create_index('ix_canvas_edges_target_id', 'canvas_edges', ['target_id'])
    op.create_index('ix_canvas_edges_source', 'canvas_edges', ['source_id'])

    op.create_table(
        'canvas_outputs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('node_id', sa.Uuid(), nullable=False),
        sa.Column('file_id', sa.Uuid(), nullable=False),
        sa.Column('thumb_file_id', sa.Uuid(), nullable=True),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('model', sa.String(length=200), nullable=False),
        sa.Column('prompt', sa.Text(), nullable=False),
        sa.Column('params', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('cost_usd', sa.Numeric(precision=10, scale=4), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(['node_id'], ['canvas_nodes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['file_id'], ['project_files.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['thumb_file_id'], ['project_files.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_canvas_outputs_node_id', 'canvas_outputs', ['node_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('canvas_outputs')
    op.drop_table('canvas_edges')
    op.drop_table('canvas_nodes')
    op.drop_table('canvases')
