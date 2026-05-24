"""initial schema

Revision ID: 001
Revises:
Create Date: 2026-05-24 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("username", sa.String(50), nullable=False),
        sa.Column("password_hash", sa.String(128), nullable=False),
        sa.Column("role", sa.String(20), server_default=sa.text("'user'::character varying")),
        sa.Column("create_time", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username"),
    )
    op.create_index("ix_users_id", "users", ["id"])
    op.create_index("ix_users_username", "users", ["username"])

    op.create_table(
        "question_banks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.String(500), server_default=sa.text("''::character varying")),
        sa.Column("source_config", postgresql.JSON(), nullable=True),
        sa.Column("create_time", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_question_banks_id", "question_banks", ["id"])

    op.create_table(
        "questions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("options", postgresql.JSON(), nullable=True),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("score", sa.Integer(), server_default=sa.text("1")),
        sa.Column("tags", postgresql.JSON(), server_default=sa.text("'[]'::json")),
        sa.Column("difficulty", sa.Integer(), server_default=sa.text("1")),
        sa.Column("bank_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["bank_id"], ["question_banks.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_questions_id", "questions", ["id"])
    op.create_index("ix_questions_bank_id", "questions", ["bank_id"])

    op.create_table(
        "exams",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("question_ids", postgresql.JSON(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), server_default=sa.text("30")),
        sa.Column("creator_id", sa.Integer(), nullable=True),
        sa.Column("is_official", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("bank_id", sa.Integer(), nullable=True),
        sa.Column("create_time", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["bank_id"], ["question_banks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["creator_id"], ["users.id"], ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_exams_id", "exams", ["id"])
    op.create_index("ix_exams_bank_id", "exams", ["bank_id"])

    op.create_table(
        "attempts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("exam_id", sa.Integer(), nullable=False),
        sa.Column("answers", postgresql.JSON(), nullable=False),
        sa.Column("score", sa.Integer(), server_default=sa.text("0")),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_attempts_id", "attempts", ["id"])
    op.create_index("ix_attempts_user_id", "attempts", ["user_id"])
    op.create_index("ix_attempts_exam_id", "attempts", ["exam_id"])

    op.create_table(
        "exam_sections",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("exam_id", sa.Integer(), nullable=False),
        sa.Column("question_type", sa.String(20), nullable=False),
        sa.Column("question_count", sa.Integer(), nullable=False),
        sa.Column("score_per_question", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["exam_id"], ["exams.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_exam_sections_id", "exam_sections", ["id"])

    op.create_table(
        "wrongs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("last_attempt", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("wrong_count", sa.Integer(), server_default=sa.text("1")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_wrongs_id", "wrongs", ["id"])
    op.create_index("ix_wrongs_user_id", "wrongs", ["user_id"])


def downgrade() -> None:
    op.drop_table("wrongs")
    op.drop_table("exam_sections")
    op.drop_table("attempts")
    op.drop_table("exams")
    op.drop_table("questions")
    op.drop_table("question_banks")
    op.drop_table("users")
