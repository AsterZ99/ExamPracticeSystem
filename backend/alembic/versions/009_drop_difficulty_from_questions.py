"""drop difficulty from questions

Revision ID: 009
Revises: 008
Create Date: 2026-05-26 14:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column("questions", "difficulty")


def downgrade() -> None:
    op.add_column("questions", sa.Column("difficulty", sa.Integer(), server_default=sa.text("1")))
