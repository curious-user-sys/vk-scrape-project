"""empty message

Revision ID: 3bb8c3e62666
Revises: e2d54af26b6c
Create Date: 2026-12-08 11:05:20.203473

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3bb8c3e62666"
down_revision: Union[str, Sequence[str], None] = "e2d54af26b6c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
