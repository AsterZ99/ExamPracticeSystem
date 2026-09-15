"""backfill attempt bank snapshots from immutable answer facts

Revision ID: 029
Revises: 028
Create Date: 2026-09-15
"""

from alembic import op
import sqlalchemy as sa


revision = "029"
down_revision = "028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Facts are already immutable and keyed by (source_type, source_id,
    # question_id).  Only copy a bank when an exam source has one unambiguous
    # bank ID; ambiguous/deleted cases remain NULL for audit/manual review.
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute(
        sa.text(
            """
            WITH source_banks AS (
                SELECT source_id,
                       MIN(bank_id_snapshot) AS bank_id_snapshot,
                       MAX(bank_name_snapshot) AS bank_name_snapshot
                  FROM answer_facts
                 WHERE source_type = 'exam'
                   AND bank_id_snapshot IS NOT NULL
                 GROUP BY source_id
                HAVING COUNT(DISTINCT bank_id_snapshot) = 1
            )
            UPDATE attempts AS a
               SET bank_id_snapshot = sb.bank_id_snapshot,
                   bank_name_snapshot = sb.bank_name_snapshot
              FROM source_banks AS sb
             WHERE a.id = sb.source_id
               AND a.bank_id_snapshot IS NULL
            """
        )
    )


def downgrade() -> None:
    # The copied values are additive snapshots; do not erase them on rollback.
    pass
