"""add visibility column to exams

Revision ID: 003
Revises: 002
Create Date: 2026-05-25 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("exams", sa.Column("visibility", sa.String(length=20), server_default=sa.text("'private'")))
    op.execute("UPDATE exams SET visibility = 'official' WHERE is_official = TRUE")
    op.execute("UPDATE exams SET visibility = 'private' WHERE is_official = FALSE OR visibility IS NULL")


def downgrade() -> None:
    op.drop_column("exams", "visibility")
