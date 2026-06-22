"""add foreign key constraints to attempts, wrongs, practice_attempts

Revision ID: 011
Revises: 010
Create Date: 2026-06-22
"""
from alembic import op
import sqlalchemy as sa


revision = "011"
down_revision = "010"


def upgrade():
    # Clean up orphaned records before adding FKs
    op.execute(
        "DELETE FROM attempts WHERE user_id NOT IN (SELECT id FROM users)"
    )
    op.execute(
        "DELETE FROM attempts WHERE exam_id NOT IN (SELECT id FROM exams)"
    )
    op.execute(
        "DELETE FROM wrongs WHERE user_id NOT IN (SELECT id FROM users)"
    )
    op.execute(
        "DELETE FROM wrongs WHERE question_id NOT IN (SELECT id FROM questions)"
    )
    op.execute(
        "DELETE FROM practice_attempts WHERE user_id NOT IN (SELECT id FROM users)"
    )
    op.execute(
        "UPDATE practice_attempts SET bank_id = NULL "
        "WHERE bank_id IS NOT NULL AND bank_id NOT IN (SELECT id FROM question_banks)"
    )

    # Add foreign keys to attempts
    op.create_foreign_key(
        "fk_attempts_user_id", "attempts", "users",
        ["user_id"], ["id"], ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_attempts_exam_id", "attempts", "exams",
        ["exam_id"], ["id"], ondelete="CASCADE",
    )

    # Add foreign keys to wrongs
    op.create_foreign_key(
        "fk_wrongs_user_id", "wrongs", "users",
        ["user_id"], ["id"], ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_wrongs_question_id", "wrongs", "questions",
        ["question_id"], ["id"], ondelete="CASCADE",
    )

    # Add foreign keys to practice_attempts
    op.create_foreign_key(
        "fk_practice_attempts_user_id", "practice_attempts", "users",
        ["user_id"], ["id"], ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_practice_attempts_bank_id", "practice_attempts", "question_banks",
        ["bank_id"], ["id"], ondelete="SET NULL",
    )


def downgrade():
    op.drop_constraint("fk_attempts_user_id", "attempts", type_="foreignkey")
    op.drop_constraint("fk_attempts_exam_id", "attempts", type_="foreignkey")
    op.drop_constraint("fk_wrongs_user_id", "wrongs", type_="foreignkey")
    op.drop_constraint("fk_wrongs_question_id", "wrongs", type_="foreignkey")
    op.drop_constraint("fk_practice_attempts_user_id", "practice_attempts", type_="foreignkey")
    op.drop_constraint("fk_practice_attempts_bank_id", "practice_attempts", type_="foreignkey")
