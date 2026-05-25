"""create question_comments table

Revision ID: 006
Revises: 005
Create Date: 2026-05-25 22:00:01.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "question_comments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), sa.ForeignKey("questions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_question_comments_id"), "question_comments", ["id"])
    op.create_index(op.f("ix_question_comments_question_id"), "question_comments", ["question_id"])
    op.create_index(op.f("ix_question_comments_user_id"), "question_comments", ["user_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_question_comments_user_id"), table_name="question_comments")
    op.drop_index(op.f("ix_question_comments_question_id"), table_name="question_comments")
    op.drop_index(op.f("ix_question_comments_id"), table_name="question_comments")
    op.drop_table("question_comments")
