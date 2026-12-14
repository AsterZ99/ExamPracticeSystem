"""SQL aggregation helpers for the staged OPT-11 answer-facts rollout.

Only compact ``GROUP BY`` results are materialised in Python.  The immutable
answer payloads in attempts/practice attempts are intentionally not parsed by
this path.  The caller keeps the legacy JSON implementation available until a
backfill parity check enables ``STATISTICS_FACT_READS``.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import and_, case, func, literal
from sqlalchemy.orm import Session

from app.models.answer_fact import AnswerFact
from app.models.attempt import Attempt
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.services.attempt_scope import scoped_attempt_ids_query


def _scoped(query: Any, bank_id: int | None) -> Any:
    if bank_id is not None:
        return query.filter(AnswerFact.bank_id_snapshot == bank_id)
    return query


# The legacy path identified one user per fact with the Python key
# ``user_id_snapshot or username_snapshot``.  Reproducing that cardinality in
# SQL is what lets the fact reader stay bounded: counting ``DISTINCT`` over an
# expression keeps the user dimension inside the aggregate instead of shipping
# one row per (question, user) pair to Python.
#
# Three terms are needed, and each maps onto exactly one legacy key class:
#   * rows with an immutable id      -> one key per distinct id
#   * rows with no id but a name     -> one key per distinct name
#   * rows with neither              -> the single shared ``None`` key
# ``COUNT`` ignores NULLs, so the name term automatically skips nameless rows
# and the last term contributes at most 1.
_NO_ID = AnswerFact.user_id_snapshot.is_(None)


def fact_distinct_user_count() -> Any:
    return (
        func.count(func.distinct(AnswerFact.user_id_snapshot))
        + func.count(func.distinct(case((_NO_ID, AnswerFact.username_snapshot), else_=None)))
        + func.count(
            func.distinct(
                case(
                    (and_(_NO_ID, AnswerFact.username_snapshot.is_(None)), literal(0)),
                    else_=None,
                )
            )
        )
    )


def answer_facts_ready(db: Session) -> bool:
    """facts 读的运行时**弱判据**：表里至少有一行。

    真正的门禁仍是流程性的 ``verify_answer_facts.py``（全局 + 逐题库 0 差异）；
    这里只用于避免“READS=true 但表完全为空”时四处面板静默显示 0。
    """

    return db.query(AnswerFact.id).limit(1).first() is not None


def collect_statistics_from_facts(
    db: Session,
    bank_id: int | None = None,
) -> dict[str, Any]:
    """Return the same statistics shape as ``analysis._collect_statistics``."""

    total_count: dict[int, int] = {}
    correct_count: dict[int, int] = {}
    metadata: dict[int, dict[str, Any]] = {}
    type_stats: dict[str, dict[str, int]] = {}

    correct_expr = func.sum(case((AnswerFact.is_correct.is_(True), 1), else_=0))
    latest_answered_at = func.max(AnswerFact.answered_at)
    grouped = _scoped(
        db.query(
            AnswerFact.question_id_snapshot,
            AnswerFact.question_type,
            AnswerFact.bank_id_snapshot,
            AnswerFact.bank_name_snapshot,
            AnswerFact.content_snapshot,
            latest_answered_at,
            func.count(AnswerFact.id),
            correct_expr,
        ),
        bank_id,
    ).group_by(
        AnswerFact.question_id_snapshot,
        AnswerFact.question_type,
        AnswerFact.bank_id_snapshot,
        AnswerFact.bank_name_snapshot,
        AnswerFact.content_snapshot,
    ).order_by(latest_answered_at.desc().nullslast())

    grouped_rows = grouped.all()
    fact_question_ids = {int(row[0]) for row in grouped_rows if row[0] is not None}
    fact_bank_ids = {int(row[2]) for row in grouped_rows if row[2] is not None}
    # Project only rows referenced by compact fact groups.  Do not
    # materialise the complete question/bank tables for a dashboard request.
    current_question_rows = (
        db.query(
            Question.id,
            Question.type,
            Question.content,
            Question.options,
            Question.answer,
            Question.bank_id,
        )
        .filter(Question.id.in_(fact_question_ids))
        .all()
        if fact_question_ids
        else []
    )
    current_questions = {
        int(row.id): {
            "id": int(row.id),
            "type": row.type,
            "content": row.content,
            "options": row.options,
            "answer": row.answer,
            "bank_id": row.bank_id,
        }
        for row in current_question_rows
    }
    current_bank_ids = {
        int(row.bank_id) for row in current_question_rows if row.bank_id is not None
    }
    bank_ids = fact_bank_ids | current_bank_ids
    bank_name_rows = (
        db.query(QuestionBank.id, QuestionBank.name)
        .filter(QuestionBank.id.in_(bank_ids))
        .all()
        if bank_ids
        else []
    )
    bank_names = {int(bank_id): name for bank_id, name in bank_name_rows}

    for qid, question_type, fact_bank_id, fact_bank_name, fact_content, _latest_at, total, correct in grouped_rows:
        qid = int(qid)
        total = int(total or 0)
        correct = int(correct or 0)
        total_count[qid] = total_count.get(qid, 0) + total
        # Keep the legacy response shape: questions answered incorrectly on
        # every attempt are absent from ``correct_count`` rather than stored
        # with an explicit zero.
        if correct:
            correct_count[qid] = correct_count.get(qid, 0) + correct
        current = current_questions.get(qid)
        metadata_item = {
            "id": qid,
            "type": str(question_type),
            "content": fact_content or (current["content"] if current else "（原题目已删除）"),
            "options": current["options"] if current else None,
            "answer": current["answer"] if current else None,
            "bank_id": fact_bank_id if fact_bank_id is not None else (current["bank_id"] if current else None),
            "bank_name": fact_bank_name or bank_names.get(
                fact_bank_id if fact_bank_id is not None else (current["bank_id"] if current else None)
            ),
            "deleted": current is None,
        }
        existing_metadata = metadata.get(qid)
        if existing_metadata is None:
            metadata[qid] = metadata_item
        elif not existing_metadata.get("bank_name") and metadata_item.get("bank_name"):
            # A question can have exam facts with a deleted bank and practice
            # facts carrying the original bank-name snapshot. Preserve the
            # name whenever any historical fact still has it.
            existing_metadata["bank_name"] = metadata_item["bank_name"]
        if existing_metadata is not None and fact_content:
            # Some legacy facts may not have content_snapshot yet. Prefer an
            # actual historical snapshot over a live-row fallback/placeholder
            # whenever one is encountered.
            fallback_content = current["content"] if current else "（原题目已删除）"
            if existing_metadata.get("content") == fallback_content:
                existing_metadata["content"] = metadata_item["content"]
        stats = type_stats.setdefault(str(question_type), {"total": 0, "correct": 0})
        stats["total"] += total
        stats["correct"] += correct

    # Distinct wrong-user count per question.  The legacy path built a Python
    # set holding one entry per (question, user) pair for the whole history;
    # this keeps the cardinality work in PostgreSQL and returns at most one
    # bounded integer per question.
    wrong_rows = _scoped(
        db.query(
            AnswerFact.question_id_snapshot,
            fact_distinct_user_count().label("wrong_users"),
        ).filter(AnswerFact.is_correct.is_(False)),
        bank_id,
    ).group_by(AnswerFact.question_id_snapshot).all()
    wrong_user_counts = {
        int(qid): int(count or 0) for qid, count in wrong_rows if qid is not None
    }

    active_user_count = int(
        _scoped(db.query(fact_distinct_user_count()), bank_id).scalar() or 0
    )

    # A white-paper exam has no AnswerFact rows, but it is still a real
    # attempt.  Count Attempt scalar columns directly so it is included
    # without loading answers/question_snapshot JSON, using the shared bank
    # attribution so a scoped request cannot disagree with the legacy path.
    #
    # Facts may have been imported before the corresponding Attempt row was
    # present in a lightweight test/migration fixture.  Unioning immutable
    # source IDs keeps the metric idempotent while still counting white
    # attempts from the scalar table.  The union is evaluated in PostgreSQL so
    # the ID collection never grows the Python heap.
    # B2：有 Attempt 行时，考试是否属于某 bank 一律按 Attempt 级归属
    # （``scoped_attempt_ids_query``，用 attempt.bank_id_snapshot 回退 Exam.bank_id）。
    # 只有「Attempt 行缺失的孤儿 fact」（迁移/测试夹具）才用 fact 的题目 bank 兜底，
    # 否则跨库组卷的考试会按题目 bank 被误算进别的 bank。
    missing_attempt = ~db.query(Attempt.id).filter(Attempt.id == AnswerFact.source_id).exists()
    fact_exam_query = db.query(AnswerFact.source_id).filter(
        AnswerFact.source_type == "exam",
        missing_attempt,
    )
    if bank_id is not None:
        fact_exam_query = fact_exam_query.filter(AnswerFact.bank_id_snapshot == bank_id)
    attempt_union = scoped_attempt_ids_query(db, bank_id).union(fact_exam_query).subquery()
    exam_attempts = int(db.query(func.count()).select_from(attempt_union).scalar() or 0)

    practice_count_query = _scoped(
        db.query(func.count(AnswerFact.id)).filter(AnswerFact.source_type == "practice"),
        bank_id,
    )
    practice_items = int(practice_count_query.scalar() or 0)

    return {
        "total_count": total_count,
        "correct_count": correct_count,
        "wrong_user_counts": wrong_user_counts,
        "metadata": metadata,
        "type_stats": type_stats,
        "active_user_count": active_user_count,
        "current_question_ids": set(current_questions),
        "exam_attempts": exam_attempts,
        "practice_items": practice_items,
    }
