"""brand kits

Revision ID: a6d3f1c8b742
Revises: e5b8c2d7a914
Create Date: 2026-12-15 10:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a6d3f1c8b742'
down_revision: Union[str, Sequence[str], None] = 'e5b8c2d7a914'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('brand_kits',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('background', sa.String(length=7), nullable=False),
    sa.Column('text', sa.String(length=7), nullable=False),
    sa.Column('accent', sa.String(length=7), nullable=False),
    sa.Column('font', sa.String(length=8), nullable=False),
    sa.Column('look', sa.String(length=8), nullable=False),
    sa.Column('voice', sa.String(length=600), nullable=False),
    sa.Column('cta', sa.String(length=100), nullable=False),
    sa.Column('logo_path', sa.String(length=300), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('brand_kits')
