"""merge_source_sync_heads

Revision ID: 9cf6b9e413dc
Revises: 3bb8c3e62666, e2d54af26b6c
Create Date: 2026-12-08 11:07:02.075791

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9cf6b9e413dc'
down_revision: Union[str, Sequence[str], None] = ('3bb8c3e62666', 'e2d54af26b6c')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
