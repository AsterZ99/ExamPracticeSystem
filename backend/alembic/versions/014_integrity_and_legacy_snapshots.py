"""preserve bank references, make practice events idempotent, and freeze legacy attempts

Revision ID: 014
Revises: 013
Create Date: 2026-09-04
"""

from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "014"
down_revision = "013"
branch_labels = None
depends_on = None


def _load_multiple(value):
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            parsed = value
    else:
        parsed = value
    if isinstance(parsed, list):
        return sorted(str(item).strip().upper() for item in parsed if str(item).strip())
    if isinstance(parsed, str):
        return sorted(part.strip().upper() for part in parsed.replace("，", ",").split(",") if part.strip())
    return [str(parsed).strip().upper()] if str(parsed).strip() else []


def _normalize_answer(value, question_type):
    if value is None:
        return [] if question_type == "multiple" else ""
    if question_type == "multiple":
        return _load_multiple(value)
    text = str(value).strip()
    if question_type == "single":
        return text.upper()
    if question_type == "judge":
        normalized = text.upper()
        if normalized in {"正确", "对", "√", "T"}:
            return "正确"
        if normalized in {"错误", "错", "×", "F"}:
            return "错误"
        return normalized
    return text


def _is_correct(user_answer, correct_answer, question_type):
    return _normalize_answer(user_answer, question_type) == _normalize_answer(correct_answer, question_type)


def _backfill_attempt_snapshots(connection) -> None:
    questions = {
        int(row["id"]): dict(row)
        for row in connection.execute(
            sa.text(
                "SELECT id, type, content, options, answer, explanation, score, tags, bank_id "
                "FROM questions"
            )
        ).mappings()
    }
    sections: dict[int, dict[str, int]] = {}
    for row in connection.execute(
        sa.text("SELECT exam_id, question_type, score_per_question FROM exam_sections")
    ).mappings():
        sections.setdefault(int(row["exam_id"]), {})[row["question_type"]] = int(row["score_per_question"])

    attempts = connection.execute(
        sa.text(
            "SELECT a.id, a.exam_id, a.answers, e.question_ids AS exam_question_ids "
            "FROM attempts a LEFT JOIN exams e ON e.id = a.exam_id"
        )
    ).mappings()
    attempts_table = sa.table(
        "attempts",
        sa.column("id", sa.Integer()),
        sa.column("question_ids", postgresql.JSON()),
        sa.column("question_snapshot", postgresql.JSON()),
        sa.column("total_score", sa.Integer()),
    )

    for row in attempts:
        answers = row["answers"] if isinstance(row["answers"], dict) else {}
        candidate_ids = []
        exam_question_ids = row["exam_question_ids"] if isinstance(row["exam_question_ids"], list) else []
        for raw_qid in [*exam_question_ids, *answers.keys()]:
            try:
                qid = int(raw_qid)
            except (TypeError, ValueError):
                continue
            if qid not in candidate_ids:
                candidate_ids.append(qid)

        snapshot = []
        total_score = 0
        for qid in candidate_ids:
            question = questions.get(qid)
            if question is None:
                snapshot.append({
                    "id": qid,
                    "type": "unknown",
                    "content": "（原题目已删除）",
                    "options": None,
                    "answer": "",
                    "explanation": "原题目已删除，无法还原当时答案。",
                    "score": 0,
                    "tags": [],
                    "bank_id": None,
                    "deleted": True,
                    "user_answer": answers.get(str(qid), ""),
                    "correct": False,
                })
                continue

            score = sections.get(int(row["exam_id"]), {}).get(question["type"], int(question["score"] or 1))
            user_answer = answers.get(str(qid), "")
            snapshot.append({
                "id": qid,
                "type": question["type"],
                "content": question["content"],
                "options": question["options"],
                "answer": question["answer"],
                "explanation": question["explanation"],
                "score": score,
                "tags": question["tags"] or [],
                "bank_id": question["bank_id"],
                "user_answer": user_answer,
                "correct": _is_correct(user_answer, question["answer"], question["type"]),
            })
            total_score += score

        connection.execute(
            attempts_table.update()
            .where(attempts_table.c.id == int(row["id"]))
            .values(question_ids=candidate_ids, question_snapshot=snapshot, total_score=total_score)
        )


def upgrade() -> None:
    op.add_column(
        "practice_attempts",
        sa.Column("event_id", sa.String(length=128), nullable=True),
    )
    op.create_unique_constraint(
        "uq_practice_attempts_user_event",
        "practice_attempts",
        ["user_id", "event_id"],
    )

    op.add_column(
        "users",
        sa.Column("must_change_password", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )

    connection = op.get_bind()
    _backfill_attempt_snapshots(connection)
    connection.execute(sa.text("UPDATE users SET must_change_password = true WHERE username = 'admin'"))

    inspector = sa.inspect(connection)
    for foreign_key in inspector.get_foreign_keys("exams"):
        if foreign_key.get("constrained_columns") == ["bank_id"]:
            op.drop_constraint(foreign_key["name"], "exams", type_="foreignkey")
            break
    op.create_foreign_key(
        "fk_exams_bank_id",
        "exams",
        "question_banks",
        ["bank_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    connection = op.get_bind()
    op.drop_constraint("fk_exams_bank_id", "exams", type_="foreignkey")
    op.create_foreign_key(
        "exams_bank_id_fkey",
        "exams",
        "question_banks",
        ["bank_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_column("users", "must_change_password")
    op.drop_constraint("uq_practice_attempts_user_event", "practice_attempts", type_="unique")
    op.drop_column("practice_attempts", "event_id")
