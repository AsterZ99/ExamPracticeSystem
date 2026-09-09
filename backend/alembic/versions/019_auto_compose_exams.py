"""add automatic exam composition mode

Revision ID: 019
Revises: 018
Create Date: 2026-09-09
"""

from alembic import op
import sqlalchemy as sa


revision = "019"
down_revision = "018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "exams",
        sa.Column("auto_compose", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("exams", "auto_compose")
