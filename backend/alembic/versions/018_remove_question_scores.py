"""move legacy question scores to exam configuration and remove the column

Revision ID: 018
Revises: 017
Create Date: 2026-09-09
"""

from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "018"
down_revision = "017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Fixed-question exams created by older import flows had no sections and
    # obtained their score from questions.score.  Move that historical
    # configuration to the exam before removing the question-level column.
    op.add_column("exams", sa.Column("question_score_map", postgresql.JSON(), nullable=True))

    connection = op.get_bind()
    question_rows = connection.execute(
        sa.text("SELECT id, type, score FROM questions")
    ).mappings()
    questions = {int(row["id"]): row for row in question_rows}

    exam_rows = connection.execute(
        sa.text("SELECT id, question_ids FROM exams WHERE question_ids IS NOT NULL")
    ).mappings()
    for exam in exam_rows:
        exam_id = int(exam["id"])
        has_sections = connection.execute(
            sa.text("SELECT 1 FROM exam_sections WHERE exam_id = :exam_id LIMIT 1"),
            {"exam_id": exam_id},
        ).first()
        if has_sections:
            continue

        question_ids = exam["question_ids"] if isinstance(exam["question_ids"], list) else []
        score_map: dict[str, int] = {}
        grouped: dict[tuple[str, int], int] = {}
        for raw_question_id in question_ids:
            try:
                question_id = int(raw_question_id)
            except (TypeError, ValueError):
                continue
            question = questions.get(question_id)
            if question is None:
                continue
            score = int(question["score"] or 1)
            score_map[str(question_id)] = score
            key = (str(question["type"]), score)
            grouped[key] = grouped.get(key, 0) + 1

        if not score_map:
            continue

        for (question_type, score), question_count in grouped.items():
            connection.execute(
                sa.text(
                    "INSERT INTO exam_sections "
                    "(exam_id, question_type, question_count, score_per_question) "
                    "VALUES (:exam_id, :question_type, :question_count, :score)"
                ),
                {
                    "exam_id": exam_id,
                    "question_type": question_type,
                    "question_count": question_count,
                    "score": score,
                },
            )
        connection.execute(
            sa.text(
                "UPDATE exams SET question_score_map = CAST(:score_map AS json) "
                "WHERE id = :exam_id"
            ),
            {"exam_id": exam_id, "score_map": json.dumps(score_map)},
        )

    op.drop_column("questions", "score")


def downgrade() -> None:
    # The removed column was only a legacy source of exam scoring.  Restoring
    # it cannot reproduce per-exam historical values for all questions safely.
    raise RuntimeError("018 cannot be downgraded without reintroducing ambiguous question scores")
