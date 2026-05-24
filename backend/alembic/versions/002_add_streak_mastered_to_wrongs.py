"""add streak and mastered to wrongs

Revision ID: 002
Revises: 001
Create Date: 2026-05-24 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("wrongs", sa.Column("streak", sa.Integer(), server_default=sa.text("0")))
    op.add_column("wrongs", sa.Column("mastered", sa.Boolean(), server_default=sa.text("false")))


def downgrade() -> None:
    op.drop_column("wrongs", "mastered")
    op.drop_column("wrongs", "streak")
