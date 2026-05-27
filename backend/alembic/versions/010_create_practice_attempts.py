"""create practice_attempts table

Revision ID: 010
Revises: 009_drop_difficulty_from_questions
Create Date: 2026-05-28
"""
from alembic import op
import sqlalchemy as sa


revision = "010"
down_revision = "009_drop_difficulty_from_questions"


def upgrade():
    op.create_table(
        "practice_attempts",
        sa.Column("id", sa.Integer(), primary_key=True, index=True),
        sa.Column("user_id", sa.Integer(), nullable=False, index=True),
        sa.Column("bank_id", sa.Integer(), nullable=True),
        sa.Column("answers", sa.JSON(), nullable=False),
        sa.Column("correct_count", sa.Integer(), default=0),
        sa.Column("total_count", sa.Integer(), default=0),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("practice_attempts")
