"""add administrator-defined bank order and default bank

Revision ID: 016
Revises: 015
Create Date: 2026-09-09
"""

from alembic import op
import sqlalchemy as sa


revision = "016"
down_revision = "015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "question_banks",
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "question_banks",
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_index("ix_question_banks_sort_order", "question_banks", ["sort_order"])
    op.create_index("ix_question_banks_is_default", "question_banks", ["is_default"])

    connection = op.get_bind()
    connection.execute(
        sa.text(
            """
            UPDATE question_banks AS bank
            SET sort_order = ordered.position
            FROM (
                SELECT id, ROW_NUMBER() OVER (ORDER BY id) - 1 AS position
                FROM question_banks
            ) AS ordered
            WHERE bank.id = ordered.id
            """
        )
    )
    connection.execute(
        sa.text(
            """
            UPDATE question_banks
            SET is_default = true
            WHERE id = (SELECT id FROM question_banks ORDER BY sort_order, id LIMIT 1)
            """
        )
    )
    op.create_index(
        "uq_question_banks_single_default",
        "question_banks",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default = true"),
    )


def downgrade() -> None:
    op.drop_index("uq_question_banks_single_default", table_name="question_banks")
    op.drop_index("ix_question_banks_is_default", table_name="question_banks")
    op.drop_index("ix_question_banks_sort_order", table_name="question_banks")
    op.drop_column("question_banks", "is_default")
    op.drop_column("question_banks", "sort_order")
