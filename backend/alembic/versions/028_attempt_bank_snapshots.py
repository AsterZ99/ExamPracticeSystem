"""add immutable bank identity snapshots to attempts

Revision ID: 028
Revises: 027
Create Date: 2026-09-15
"""

from alembic import op
import sqlalchemy as sa


revision = "028"
down_revision = "027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attempts", sa.Column("bank_id_snapshot", sa.Integer(), nullable=True))
    op.add_column("attempts", sa.Column("bank_name_snapshot", sa.String(length=100), nullable=True))
    op.create_index("ix_attempts_bank_id_snapshot", "attempts", ["bank_id_snapshot"], unique=False)

    # Populate rows that still have live exam/bank references without
    # rewriting immutable result payloads.  Rows whose exam was deleted stay
    # NULL and are reported by the restartable backfill/audit tooling.
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                """
                UPDATE attempts AS a
                   SET bank_id_snapshot = e.bank_id,
                       bank_name_snapshot = qb.name
                  FROM exams AS e
             LEFT JOIN question_banks AS qb ON qb.id = e.bank_id
                 WHERE a.exam_id = e.id
                   AND a.bank_id_snapshot IS NULL
                """
            )
        )


def downgrade() -> None:
    op.drop_index("ix_attempts_bank_id_snapshot", table_name="attempts")
    op.drop_column("attempts", "bank_name_snapshot")
    op.drop_column("attempts", "bank_id_snapshot")
