"""enforce one attempt for each exam session

Revision ID: 024
Revises: 023
Create Date: 2026-09-13
"""

from alembic import op
import sqlalchemy as sa


revision = "024"
down_revision = "023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Read-only preflight: the unique index must never discard historical
    # attempts.  Stop with the concrete session IDs/counts so an operator can
    # reconcile duplicates in an isolated copy before retrying the migration.
    bind = op.get_bind()
    duplicates = bind.execute(
        sa.text(
            "SELECT session_id, COUNT(*) AS row_count "
            "FROM attempts WHERE session_id IS NOT NULL "
            "GROUP BY session_id HAVING COUNT(*) > 1 "
            "ORDER BY session_id LIMIT 20"
        )
    ).fetchall()
    if duplicates:
        details = ", ".join(f"session_id={row[0]} count={row[1]}" for row in duplicates)
        raise RuntimeError(
            "Cannot create uq_attempts_session_id: duplicate session-backed attempts detected ("
            f"{details}). Reconcile duplicates without deleting historical scores and without "
            "merging their totals: keep every attempt row and clear the erroneous association "
            "instead by setting session_id = NULL on the redundant one (session_id is nullable and "
            "this index is partial), then rerun the migration."
        )
    # ``session_id`` is nullable for historical attempts created before exam
    # sessions existed. The partial index keeps those rows valid while making
    # the idempotency contract explicit for all session-backed attempts.
    op.create_index(
        "uq_attempts_session_id",
        "attempts",
        ["session_id"],
        unique=True,
        postgresql_where=sa.text("session_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_attempts_session_id", table_name="attempts")
