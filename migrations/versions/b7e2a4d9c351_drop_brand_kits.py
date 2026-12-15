"""drop brand kits

Revision ID: b7e2a4d9c351
Revises: a6d3f1c8b742
Create Date: 2026-12-15 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b7e2a4d9c351'
down_revision: Union[str, Sequence[str], None] = 'a6d3f1c8b742'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("DROP TABLE IF EXISTS brand_kits")


def downgrade() -> None:
    """Downgrade schema."""
