"""store immutable question text in answer facts

Revision ID: 027
Revises: 026
Create Date: 2026-09-14
"""

from alembic import op
import sqlalchemy as sa


revision = "027"
down_revision = "026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("answer_facts", sa.Column("content_snapshot", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("answer_facts", "content_snapshot")
