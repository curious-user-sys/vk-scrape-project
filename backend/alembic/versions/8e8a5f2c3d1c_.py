"""empty message

Revision ID: 8e8a5f2c3d1c
Revises: ffab1921389a
Create Date: 2026-12-08 11:00:44.259793

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '8e8a5f2c3d1c'
down_revision: Union[str, Sequence[str], None] = 'ffab1921389a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "sources",
        sa.Column(
            "sync_status",
            sa.String(length=20),
            server_default="ready",
            nullable=False,
        ),
    )
    op.add_column(
        "sources",
        sa.Column("sync_error", sa.Text(), nullable=True),
    )
    op.create_index("ix_sources_sync_status", "sources", ["sync_status"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_sources_sync_status", table_name="sources")
    op.drop_column("sources", "sync_error")
    op.drop_column("sources", "sync_status")