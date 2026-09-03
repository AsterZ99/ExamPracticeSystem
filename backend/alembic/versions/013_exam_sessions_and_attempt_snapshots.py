"""add exam sessions, attempt snapshots, and unique wrong records

Revision ID: 013
Revises: 012
Create Date: 2026-09-03
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "013"
down_revision = "012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "exam_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("exam_id", sa.Integer(), nullable=False),
        sa.Column("question_ids", postgresql.JSON(), nullable=False),
        sa.Column("question_snapshot", postgresql.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["exam_id"], ["exams.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_exam_sessions_id", "exam_sessions", ["id"])
    op.create_index("ix_exam_sessions_user_id", "exam_sessions", ["user_id"])
    op.create_index("ix_exam_sessions_exam_id", "exam_sessions", ["exam_id"])

    op.add_column("attempts", sa.Column("total_score", sa.Integer(), nullable=True))
    op.add_column("attempts", sa.Column("question_ids", postgresql.JSON(), nullable=True))
    op.add_column("attempts", sa.Column("question_snapshot", postgresql.JSON(), nullable=True))
    op.add_column("attempts", sa.Column("session_id", sa.Integer(), nullable=True))
    op.create_index("ix_attempts_session_id", "attempts", ["session_id"])
    op.create_foreign_key(
        "fk_attempts_session_id", "attempts", "exam_sessions",
        ["session_id"], ["id"], ondelete="SET NULL",
    )

    # Existing databases may contain duplicate rows from the old read-then-insert
    # implementation. Merge them before adding the concurrency constraint.
    op.execute(
        """
        WITH grouped AS (
            SELECT
                min(id) AS keep_id,
                sum(coalesce(wrong_count, 1)) AS wrong_count,
                max(last_attempt) AS last_attempt,
                max(coalesce(streak, 0)) AS streak,
                bool_or(coalesce(mastered, false)) AS mastered
            FROM wrongs
            GROUP BY user_id, question_id
        )
        UPDATE wrongs AS w
        SET wrong_count = g.wrong_count,
            last_attempt = g.last_attempt,
            streak = g.streak,
            mastered = g.mastered
        FROM grouped AS g
        WHERE w.id = g.keep_id
        """
    )
    op.execute(
        """
        DELETE FROM wrongs AS duplicate
        USING wrongs AS keeper
        WHERE duplicate.user_id = keeper.user_id
          AND duplicate.question_id = keeper.question_id
          AND duplicate.id > keeper.id
        """
    )
    op.create_unique_constraint(
        "uq_wrongs_user_question", "wrongs", ["user_id", "question_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_wrongs_user_question", "wrongs", type_="unique")
    op.drop_constraint("fk_attempts_session_id", "attempts", type_="foreignkey")
    op.drop_index("ix_attempts_session_id", table_name="attempts")
    op.drop_column("attempts", "session_id")
    op.drop_column("attempts", "question_snapshot")
    op.drop_column("attempts", "question_ids")
    op.drop_column("attempts", "total_score")
    op.drop_index("ix_exam_sessions_exam_id", table_name="exam_sessions")
    op.drop_index("ix_exam_sessions_user_id", table_name="exam_sessions")
    op.drop_index("ix_exam_sessions_id", table_name="exam_sessions")
    op.drop_table("exam_sessions")
