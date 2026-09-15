"""fill missing attempt bank names from immutable facts

Revision ID: 030
Revises: 029
Create Date: 2026-09-15
"""

from alembic import op
import sqlalchemy as sa


revision = "030"
down_revision = "029"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
                   AND bank_name_snapshot IS NOT NULL
                 GROUP BY source_id
                HAVING COUNT(DISTINCT bank_id_snapshot) = 1
            )
            UPDATE attempts AS a
               SET bank_id_snapshot = COALESCE(a.bank_id_snapshot, sb.bank_id_snapshot),
                   bank_name_snapshot = COALESCE(a.bank_name_snapshot, sb.bank_name_snapshot)
              FROM source_banks AS sb
             WHERE a.id = sb.source_id
               AND (a.bank_id_snapshot IS NULL OR a.bank_name_snapshot IS NULL)
            """
        )
    )


def downgrade() -> None:
    # Snapshot values are additive and cannot be safely distinguished from
    # values created by the application; retain them on downgrade.
    pass
