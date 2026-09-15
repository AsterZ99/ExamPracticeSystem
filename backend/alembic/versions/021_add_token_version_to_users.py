"""add server-side JWT token versioning

Revision ID: 021
Revises: 020
Create Date: 2026-09-12
"""

from alembic import op
import sqlalchemy as sa


revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A server default backfills existing users atomically while keeping the
    # column non-null for all future rows.
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("users", "token_version")
