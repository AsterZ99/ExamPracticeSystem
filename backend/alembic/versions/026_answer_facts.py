"""add immutable answer facts for SQL statistics

Revision ID: 026
Revises: 025
Create Date: 2026-09-14
"""

from alembic import op
import sqlalchemy as sa


revision = "026"
down_revision = "025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "answer_facts",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("user_id_snapshot", sa.Integer(), nullable=True),
        sa.Column("username_snapshot", sa.String(length=50), nullable=True),
        sa.Column("exam_id_snapshot", sa.Integer(), nullable=True),
        sa.Column("exam_name_snapshot", sa.String(length=100), nullable=True),
        sa.Column("bank_id_snapshot", sa.Integer(), nullable=True),
        sa.Column("bank_name_snapshot", sa.String(length=100), nullable=True),
        sa.Column("question_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("question_type", sa.String(length=20), nullable=False),
        sa.Column("is_correct", sa.Boolean(), nullable=False),
        sa.Column("awarded_score", sa.Integer(), nullable=True),
        sa.Column("max_score", sa.Integer(), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("source_type IN ('exam', 'practice')", name="ck_answer_facts_source_type"),
        sa.UniqueConstraint(
            "source_type",
            "source_id",
            "question_id_snapshot",
            name="uq_answer_facts_source_question",
        ),
    )
    op.create_index("ix_answer_facts_id", "answer_facts", ["id"], unique=False)
    op.create_index("ix_answer_facts_bank_answered_at", "answer_facts", ["bank_id_snapshot", "answered_at"])
    op.create_index("ix_answer_facts_user_answered_at", "answer_facts", ["user_id_snapshot", "answered_at"])
    op.create_index("ix_answer_facts_question_correct", "answer_facts", ["question_id_snapshot", "is_correct"])
    op.create_index(
        "ix_answer_facts_bank_type_correct",
        "answer_facts",
        ["bank_id_snapshot", "question_type", "is_correct"],
    )
    op.create_index("ix_answer_facts_source", "answer_facts", ["source_type", "source_id"])


def downgrade() -> None:
    op.drop_index("ix_answer_facts_source", table_name="answer_facts")
    op.drop_index("ix_answer_facts_bank_type_correct", table_name="answer_facts")
    op.drop_index("ix_answer_facts_question_correct", table_name="answer_facts")
    op.drop_index("ix_answer_facts_user_answered_at", table_name="answer_facts")
    op.drop_index("ix_answer_facts_bank_answered_at", table_name="answer_facts")
    op.drop_index("ix_answer_facts_id", table_name="answer_facts")
    op.drop_table("answer_facts")
