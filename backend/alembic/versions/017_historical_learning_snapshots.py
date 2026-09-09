"""preserve learning statistics after deleting live entities

Revision ID: 017
Revises: 016
Create Date: 2026-09-09
"""

from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "017"
down_revision = "016"
branch_labels = None
depends_on = None


def _json(value):
    return value if isinstance(value, (dict, list)) else ([] if value is None else value)


def _normalized(value, question_type):
    if value is None:
        return [] if question_type == "multiple" else ""
    if question_type == "multiple":
        parsed = value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                parsed = value
        if isinstance(parsed, list):
            return sorted(str(item).strip().upper() for item in parsed if str(item).strip())
        return sorted(part.strip().upper() for part in str(parsed).replace("，", ",").split(",") if part.strip())
    text = str(value).strip()
    if question_type == "judge":
        if text.upper() in {"正确", "对", "√", "T"}:
            return "正确"
        if text.upper() in {"错误", "错", "×", "F"}:
            return "错误"
    return text.upper() if question_type == "single" else text


def _correct(user_answer, correct_answer, question_type):
    return _normalized(user_answer, question_type) == _normalized(correct_answer, question_type)


def _replace_fk(connection, table: str, columns: list[str], referred: str, name: str, ondelete: str):
    inspector = sa.inspect(connection)
    for fk in inspector.get_foreign_keys(table):
        if fk.get("constrained_columns") == columns and fk.get("referred_table") == referred:
            if fk.get("name"):
                op.drop_constraint(fk["name"], table, type_="foreignkey")
    op.create_foreign_key(name, table, referred, columns, ["id"], ondelete=ondelete)


def upgrade() -> None:
    op.add_column("attempts", sa.Column("user_id_snapshot", sa.Integer(), nullable=True))
    op.add_column("attempts", sa.Column("username_snapshot", sa.String(length=50), nullable=True))
    op.add_column("attempts", sa.Column("exam_name_snapshot", sa.String(length=100), nullable=True))

    op.add_column("practice_attempts", sa.Column("user_id_snapshot", sa.Integer(), nullable=True))
    op.add_column("practice_attempts", sa.Column("username_snapshot", sa.String(length=50), nullable=True))
    op.add_column("practice_attempts", sa.Column("bank_id_snapshot", sa.Integer(), nullable=True))
    op.add_column("practice_attempts", sa.Column("bank_name_snapshot", sa.String(length=100), nullable=True))
    op.add_column("practice_attempts", sa.Column("question_snapshot", postgresql.JSON(), nullable=True))

    op.add_column("knowledge_supplements", sa.Column("question_id_snapshot", sa.Integer(), nullable=True))
    op.add_column("knowledge_supplements", sa.Column("question_content_snapshot", sa.Text(), nullable=True))
    op.add_column("knowledge_supplements", sa.Column("username_snapshot", sa.String(length=50), nullable=True))

    connection = op.get_bind()
    questions = {
        int(row["id"]): dict(row)
        for row in connection.execute(
            sa.text(
                "SELECT q.id, q.type, q.content, q.options, q.answer, q.explanation, "
                "q.score, q.tags, q.bank_id, b.name AS bank_name "
                "FROM questions q LEFT JOIN question_banks b ON b.id = q.bank_id"
            )
        ).mappings()
    }
    users = {
        int(row["id"]): row["username"]
        for row in connection.execute(sa.text("SELECT id, username FROM users")).mappings()
    }
    banks = {
        int(row["id"]): row["name"]
        for row in connection.execute(sa.text("SELECT id, name FROM question_banks")).mappings()
    }
    exams = {
        int(row["id"]): row["name"]
        for row in connection.execute(sa.text("SELECT id, name FROM exams")).mappings()
    }

    attempts_table = sa.table(
        "attempts",
        sa.column("id", sa.Integer()),
        sa.column("user_id_snapshot", sa.Integer()),
        sa.column("username_snapshot", sa.String()),
        sa.column("exam_name_snapshot", sa.String()),
        sa.column("question_snapshot", postgresql.JSON()),
    )
    attempt_rows = connection.execute(
        sa.text("SELECT id, user_id, exam_id, answers, question_snapshot FROM attempts")
    ).mappings()
    for row in attempt_rows:
        raw_snapshot = row["question_snapshot"]
        snapshot = list(raw_snapshot) if isinstance(raw_snapshot, list) else []
        enriched = []
        for raw_item in snapshot:
            if not isinstance(raw_item, dict):
                continue
            item = dict(raw_item)
            try:
                qid = int(item["id"])
            except (KeyError, TypeError, ValueError):
                enriched.append(item)
                continue
            question = questions.get(qid)
            if question:
                item.setdefault("bank_id", question["bank_id"])
                item.setdefault("bank_name", question["bank_name"])
                item.setdefault("tags", _json(question["tags"]))
            enriched.append(item)
        user_id = row["user_id"]
        exam_id = row["exam_id"]
        connection.execute(
            attempts_table.update()
            .where(attempts_table.c.id == int(row["id"]))
            .values(
                user_id_snapshot=user_id,
                username_snapshot=users.get(int(user_id)) if user_id is not None else None,
                exam_name_snapshot=exams.get(int(exam_id)) if exam_id is not None else None,
                question_snapshot=enriched,
            )
        )

    practice_table = sa.table(
        "practice_attempts",
        sa.column("id", sa.Integer()),
        sa.column("user_id_snapshot", sa.Integer()),
        sa.column("username_snapshot", sa.String()),
        sa.column("bank_id_snapshot", sa.Integer()),
        sa.column("bank_name_snapshot", sa.String()),
        sa.column("question_snapshot", postgresql.JSON()),
    )
    practice_rows = connection.execute(
        sa.text("SELECT id, user_id, bank_id, answers FROM practice_attempts")
    ).mappings()
    for row in practice_rows:
        answers = row["answers"] if isinstance(row["answers"], dict) else {}
        snapshot = []
        for raw_qid, user_answer in answers.items():
            try:
                qid = int(raw_qid)
            except (TypeError, ValueError):
                continue
            question = questions.get(qid)
            if not question:
                snapshot.append({
                    "id": qid,
                    "type": "unknown",
                    "content": "（原题目已删除）",
                    "options": None,
                    "answer": "",
                    "explanation": "原题目已删除，无法还原当时答案。",
                    "score": 0,
                    "tags": [],
                    "bank_id": row["bank_id"],
                    "bank_name": banks.get(row["bank_id"]),
                    "user_answer": user_answer,
                    "correct": False,
                    "deleted": True,
                })
                continue
            snapshot.append({
                "id": qid,
                "type": question["type"],
                "content": question["content"],
                "options": question["options"],
                "answer": question["answer"],
                "explanation": question["explanation"],
                "score": question["score"] or 1,
                "tags": _json(question["tags"]),
                "bank_id": question["bank_id"],
                "bank_name": question["bank_name"],
                "user_answer": user_answer,
                "correct": _correct(user_answer, question["answer"], question["type"]),
            })
        # Correctness is intentionally recalculated by the application for
        # legacy rows; the snapshot still preserves all question context.
        connection.execute(
            practice_table.update()
            .where(practice_table.c.id == int(row["id"]))
            .values(
                user_id_snapshot=row["user_id"],
                username_snapshot=users.get(int(row["user_id"])) if row["user_id"] is not None else None,
                bank_id_snapshot=row["bank_id"],
                bank_name_snapshot=banks.get(row["bank_id"]),
                question_snapshot=snapshot,
            )
        )

    supplement_table = sa.table(
        "knowledge_supplements",
        sa.column("id", sa.Integer()),
        sa.column("question_id_snapshot", sa.Integer()),
        sa.column("question_content_snapshot", sa.Text()),
        sa.column("username_snapshot", sa.String()),
    )
    supplement_rows = connection.execute(
        sa.text("SELECT id, question_id, user_id FROM knowledge_supplements")
    ).mappings()
    for row in supplement_rows:
        question = questions.get(int(row["question_id"])) if row["question_id"] is not None else None
        connection.execute(
            supplement_table.update()
            .where(supplement_table.c.id == int(row["id"]))
            .values(
                question_id_snapshot=row["question_id"],
                question_content_snapshot=question["content"] if question else "（原题目已删除）",
                username_snapshot=users.get(int(row["user_id"])) if row["user_id"] is not None else None,
            )
        )

    # The live FK is only a convenience reference.  Historical identity is
    # kept above, so deletes must detach rather than cascade history away.
    _replace_fk(connection, "attempts", ["user_id"], "users", "fk_attempts_user_id_history", "SET NULL")
    _replace_fk(connection, "attempts", ["exam_id"], "exams", "fk_attempts_exam_id_history", "SET NULL")
    _replace_fk(connection, "practice_attempts", ["user_id"], "users", "fk_practice_attempts_user_id_history", "SET NULL")
    _replace_fk(connection, "knowledge_supplements", ["question_id"], "questions", "fk_supplements_question_id_history", "SET NULL")
    _replace_fk(connection, "knowledge_supplements", ["user_id"], "users", "fk_supplements_user_id_history", "SET NULL")
    _replace_fk(connection, "exams", ["creator_id"], "users", "fk_exams_creator_id_history", "SET NULL")

    op.alter_column("attempts", "user_id", existing_type=sa.Integer(), nullable=True)
    op.alter_column("attempts", "exam_id", existing_type=sa.Integer(), nullable=True)
    op.alter_column("practice_attempts", "user_id", existing_type=sa.Integer(), nullable=True)
    op.alter_column("knowledge_supplements", "question_id", existing_type=sa.Integer(), nullable=True)
    op.alter_column("knowledge_supplements", "user_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    # Historical rows cannot safely be converted back to cascading, required
    # references once their live entities have been deleted.
    raise RuntimeError("017 cannot be downgraded after historical references may be detached")
