"""add exam session lifecycle, drafts, and marked questions

Revision ID: 022
Revises: 021
Create Date: 2026-09-13
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "022"
down_revision = "021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add nullable first so existing installations can be backfilled without
    # blocking the table on a non-existent default value.
    op.add_column("exam_sessions", sa.Column("status", sa.String(length=20), nullable=True))
    op.add_column("exam_sessions", sa.Column("draft_answers", postgresql.JSON(), nullable=True))
    op.add_column("exam_sessions", sa.Column("marked_question_ids", postgresql.JSON(), nullable=True))
    op.add_column("exam_sessions", sa.Column("draft_updated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("exam_sessions", sa.Column("submission_reason", sa.String(length=20), nullable=True))

    op.execute(
        """
        UPDATE exam_sessions
        SET status = CASE
                WHEN submitted_at IS NOT NULL THEN 'submitted'
                WHEN expires_at <= CURRENT_TIMESTAMP THEN 'expired'
                ELSE 'active'
            END,
            draft_answers = COALESCE(draft_answers, '{}'::json),
            marked_question_ids = COALESCE(marked_question_ids, '[]'::json)
        """
    )
    # Keep the newest active row if an old deployment somehow created
    # duplicates before the partial unique index existed.
    op.execute(
        """
        WITH ranked AS (
            SELECT id, row_number() OVER (PARTITION BY user_id, exam_id ORDER BY id DESC) AS rn
            FROM exam_sessions
            WHERE status = 'active'
        )
        UPDATE exam_sessions AS s
        SET status = 'expired', submission_reason = 'timeout'
        FROM ranked AS r
        WHERE s.id = r.id AND r.rn > 1
        """
    )

    op.alter_column("exam_sessions", "status", nullable=False, server_default="active")
    op.alter_column("exam_sessions", "draft_answers", nullable=False, server_default=sa.text("'{}'::json"))
    op.alter_column("exam_sessions", "marked_question_ids", nullable=False, server_default=sa.text("'[]'::json"))
    op.create_index("ix_exam_sessions_status", "exam_sessions", ["status"])
    op.create_index(
        "uq_exam_sessions_user_exam_active",
        "exam_sessions",
        ["user_id", "exam_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )


def downgrade() -> None:
    op.drop_index("uq_exam_sessions_user_exam_active", table_name="exam_sessions")
    op.drop_index("ix_exam_sessions_status", table_name="exam_sessions")
    op.drop_column("exam_sessions", "submission_reason")
    op.drop_column("exam_sessions", "draft_updated_at")
    op.drop_column("exam_sessions", "marked_question_ids")
    op.drop_column("exam_sessions", "draft_answers")
    op.drop_column("exam_sessions", "status")
