from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from datetime import datetime, timezone

from app.core.database import get_db
from app.core.security import get_current_user_id, require_admin
from app.models.question import Question
from app.models.attempt import Attempt
from app.models.practice_attempt import PracticeAttempt
from app.models.wrong import Wrong
from app.models.question_bank import QuestionBank
from app.models.user import User
from app.schemas.question_bank import BankOut
from app.services.answers import is_correct_answer, normalize_answer, update_wrong_on_incorrect
from app.services.history import (
    historical_answered_items,
    item_correct,
    record_bank_id,
    record_bank_name,
    record_user_id,
    record_username,
)

router = APIRouter(prefix="/analysis", tags=["analysis"])


def _question_dict(question: Question) -> dict[str, Any]:
    return {
        "id": question.id,
        "type": question.type,
        "content": question.content,
        "options": question.options,
        "answer": question.answer,
        "explanation": question.explanation,
        "score": question.score or 1,
        "tags": list(question.tags or []),
        "bank_id": question.bank_id,
    }


def _historical_item(item: dict[str, Any], question: Question | None) -> dict[str, Any]:
    """Merge a legacy/current question fallback without overwriting snapshots."""
    merged = _question_dict(question) if question else {"id": item.get("id")}
    merged.update(item)
    return merged


def _collect_statistics(db: Session, bank_id: int | None = None) -> dict[str, Any]:
    """Aggregate answered historical events, including deleted questions/banks."""
    current_questions = {q.id: q for q in db.query(Question).all()}
    bank_names = {bank.id: bank.name for bank in db.query(QuestionBank).all()}
    total_count: dict[int, int] = {}
    correct_count: dict[int, int] = {}
    wrong_users: dict[int, set[object]] = {}
    metadata: dict[int, dict[str, Any]] = {}
    type_stats: dict[str, dict[str, int]] = {}
    active_users: set[object] = set()
    exam_attempts = 0
    practice_items = 0

    def consume(record: Any, is_exam: bool) -> None:
        nonlocal exam_attempts, practice_items
        matched = False
        user_key: object = record_user_id(record) or record_username(record)
        for qid, raw_item, user_answer, fallback_correct in historical_answered_items(record):
            item = _historical_item(raw_item, current_questions.get(qid))
            if not isinstance(item.get("type"), str):
                continue
            if not item.get("bank_name") and item.get("bank_id") in bank_names:
                item["bank_name"] = bank_names[item["bank_id"]]
            item_bank_id = record_bank_id(record, item)
            if bank_id is not None and item_bank_id != bank_id:
                continue
            matched = True
            metadata[qid] = item
            total_count[qid] = total_count.get(qid, 0) + 1
            correct = item_correct(item, user_answer) if item.get("answer") is not None else fallback_correct
            if correct:
                correct_count[qid] = correct_count.get(qid, 0) + 1
            else:
                wrong_users.setdefault(qid, set()).add(user_key)
            question_type = str(item["type"])
            stats = type_stats.setdefault(question_type, {"total": 0, "correct": 0})
            stats["total"] += 1
            if correct:
                stats["correct"] += 1
            if not is_exam:
                practice_items += 1
        if matched:
            active_users.add(user_key)
            if is_exam:
                exam_attempts += 1

    for attempt in db.query(Attempt).filter(Attempt.answers.isnot(None)).all():
        consume(attempt, True)
    for practice in db.query(PracticeAttempt).all():
        consume(practice, False)

    return {
        "total_count": total_count,
        "correct_count": correct_count,
        "wrong_users": wrong_users,
        "metadata": metadata,
        "type_stats": type_stats,
        "active_users": active_users,
        "current_question_ids": set(current_questions),
        "exam_attempts": exam_attempts,
        "practice_items": practice_items,
    }


@router.get("/questions")
def analysis_questions(
    bank_id: int | None = Query(None),
    min_attempts: int = Query(3, ge=1),
    limit: int = Query(50, ge=1, le=200),
    sort: str = Query("wrongs", pattern="^(wrongs|difficulty)$"),
    db: Session = Depends(get_db),
    _=Depends(get_current_user_id),
):
    """Per-question analysis: correct rate & wrong frequency."""
    stats = _collect_statistics(db, bank_id)
    result = []
    for qid, tc in stats["total_count"].items():
        if tc < min_attempts:
            continue
        item = stats["metadata"].get(qid, {"id": qid, "content": "（原题目已删除）", "type": "unknown"})
        cc = stats["correct_count"].get(qid, 0)
        ic = tc - cc
        uuw = len(stats["wrong_users"].get(qid, set()))
        result.append({
            "question_id": qid,
            "content": item.get("content", "（原题目已删除）"),
            "type": item.get("type", "unknown"),
            "bank_id": item.get("bank_id"),
            "bank_name": item.get("bank_name") or "已删除题库",
            "deleted": item.get("deleted", qid not in stats["current_question_ids"]),
            "total_attempts": tc,
            "correct_count": cc,
            "correct_rate": round(cc / tc, 4),
            "wrong_count": ic,
            "unique_users_wrong": uuw,
        })

    if sort == "difficulty":
        result.sort(key=lambda r: r["correct_rate"])
    else:
        result.sort(key=lambda r: -r["wrong_count"])

    return result[:limit]


@router.get("/dashboard")
def analysis_dashboard(
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user_id),
):
    """Summary dashboard stats for analysis."""
    stats = _collect_statistics(db, bank_id)
    if not stats["total_count"]:
        return {
            "total_questions_attempted": 0,
            "exam_attempts": 0,
            "practice_items": 0,
            "total_users_active": 0,
            "overall_correct_rate": 0,
            "worst_questions": [],
            "most_wrong_questions": [],
        }

    total_count = stats["total_count"]
    correct_count = stats["correct_count"]
    total_correct = sum(correct_count.values())
    total_answered = sum(total_count.values())

    worst = []
    most_wrong = []

    for qid, tc in total_count.items():
        if tc < 3:
            continue
        item = stats["metadata"].get(qid, {})
        cc = correct_count.get(qid, 0)
        ic = tc - cc  # incorrect count derived from attempts (consistent with correct_rate)
        uuw = len(stats["wrong_users"].get(qid, set()))
        item = {
            "question_id": qid,
            "content": item.get("content", "（原题目已删除）"),
            "type": item.get("type", "unknown"),
            "bank_id": item.get("bank_id"),
            "bank_name": item.get("bank_name") or "已删除题库",
            "total_attempts": tc,
            "correct_rate": round(cc / tc, 4),
            "wrong_count": ic,
            "unique_users_wrong": uuw,
        }
        if ic > 0:
            worst.append(item)
            most_wrong.append(item)

    worst.sort(key=lambda x: x["correct_rate"])
    most_wrong.sort(key=lambda x: -x["wrong_count"])

    type_labels = {"single": "单选题", "multiple": "多选题", "judge": "判断题", "fill": "填空题", "essay": "简答题"}
    type_accuracy = [
        {
            "type": t,
            "label": type_labels.get(t, t),
            "total": s["total"],
            "correct": s["correct"],
            "correct_rate": round(s["correct"] / s["total"], 4) if s["total"] else 0,
        }
        for t, s in sorted(stats["type_stats"].items())
    ]

    return {
        "total_questions_attempted": sum(total_count.values()),
        "exam_attempts": stats["exam_attempts"],
        "practice_items": stats["practice_items"],
        "total_users_active": len(stats["active_users"]),
        "overall_correct_rate": round(total_correct / total_answered, 4) if total_answered else 0,
        "type_accuracy": type_accuracy,
        "worst_questions": worst[:10],
        "most_wrong_questions": most_wrong[:10],
    }


@router.get("/admin-dashboard")
def admin_dashboard(
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """Admin operational dashboard: user activity, bank usage, type accuracy, recent submissions."""

    # 1. User activity ranking (top 20), counted from immutable events.
    activity_map: dict[object, dict[str, Any]] = {}
    for record in db.query(Attempt).filter(Attempt.answers.isnot(None)).all():
        key = record_user_id(record) or record_username(record)
        item = activity_map.setdefault(key, {
            "user_id": record_user_id(record),
            "username": record_username(record),
            "attempt_count": 0,
            "total_score": 0,
        })
        item["attempt_count"] += sum(1 for _ in historical_answered_items(record))
        item["total_score"] += record.score or 0
    for record in db.query(PracticeAttempt).all():
        key = record_user_id(record) or record_username(record)
        item = activity_map.setdefault(key, {
            "user_id": record_user_id(record),
            "username": record_username(record),
            "attempt_count": 0,
            "total_score": 0,
        })
        item["attempt_count"] += sum(1 for _ in historical_answered_items(record))

    user_activity = sorted(
        activity_map.values(),
        key=lambda item: (-item["attempt_count"], item["user_id"]),
    )[:20]

    # 2. Bank usage.  Historical bank names are retained even when the bank
    # row no longer exists.
    bank_usage_map: dict[int | None, dict[str, Any]] = {
        bank.id: {"bank_id": bank.id, "bank_name": bank.name, "attempt_count": 0}
        for bank in db.query(QuestionBank).order_by(QuestionBank.sort_order, QuestionBank.id).all()
    }
    for record in [
        *db.query(Attempt).filter(Attempt.answers.isnot(None)).all(),
        *db.query(PracticeAttempt).all(),
    ]:
        for _, item, _, _ in historical_answered_items(record):
            historical_bank_id = record_bank_id(record, item)
            if historical_bank_id not in bank_usage_map:
                bank_usage_map[historical_bank_id] = {
                    "bank_id": historical_bank_id,
                    "bank_name": record_bank_name(record, item) or "已删除题库",
                    "attempt_count": 0,
                }
            bank_usage_map[historical_bank_id]["attempt_count"] += 1
    bank_usage = list(bank_usage_map.values())

    # 3. Recent submissions (latest 20)
    recent_attempts = db.query(Attempt).order_by(Attempt.timestamp.desc()).limit(20).all()
    recent_submissions = [
        {
            "attempt_id": a.id,
            "user_id": record_user_id(a),
            "username": record_username(a),
            "exam_id": a.exam_id,
            "exam_name": a.exam_name_snapshot or f"试卷#{a.exam_id or '已删除'}",
            "score": a.score,
            "timestamp": a.timestamp.isoformat() if a.timestamp else None,
        }
        for a in recent_attempts
    ]

    return {
        "user_activity": user_activity,
        "bank_usage": bank_usage,
        "recent_submissions": recent_submissions,
    }


@router.post("/generate-bank", response_model=BankOut, status_code=status.HTTP_201_CREATED)
def generate_mistake_bank(
    name: str | None = Query(None, min_length=1, max_length=100),
    description: str = Query(""),
    source_bank_id: int | None = Query(None),
    threshold: float = Query(0.4, ge=0.0, le=1.0),
    max_questions: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """Generate a new bank from difficult questions (correct_rate <= threshold)."""
    # Auto-construct name if not provided
    if not name:
        if source_bank_id:
            src = db.query(QuestionBank).filter(QuestionBank.id == source_bank_id).first()
            name = f"{src.name}易错题集" if src else "易错题集"
        else:
            name = "易错题集"

    q_filter = []
    if source_bank_id:
        q_filter.append(Question.bank_id == source_bank_id)
    questions = db.query(Question).filter(*q_filter).all()
    q_ids = [q.id for q in questions]
    if not q_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No questions found in source bank")

    source_stats = _collect_statistics(db, source_bank_id)
    correct_count = source_stats["correct_count"]
    total_count = source_stats["total_count"]

    selected = []
    for q in questions:
        tc = total_count.get(q.id, 0)
        if tc < 3:
            continue
        cc = correct_count.get(q.id, 0)
        rate = cc / tc
        if rate <= threshold:
            selected.append(q.id)

    if not selected:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No difficult questions found at this threshold")

    selected = selected[:max_questions]

    id_to_question = {q.id: q for q in questions}
    bank = QuestionBank(
        name=name,
        description=description,
        sort_order=(db.query(func.max(QuestionBank.sort_order)).scalar() or -1) + 1,
        source_config={
            "type": "auto_mistake",
            "question_ids": selected,
            "threshold": threshold,
            "source_bank_id": source_bank_id,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_questions": len(selected),
        },
    )
    db.add(bank)
    db.flush()  # 先拿到 bank.id

    # 将易错题目复制进新题库（原题库保持不动），否则生成的题库是空壳
    for qid in selected:
        src = id_to_question[qid]
        db.add(Question(
            type=src.type,
            content=src.content,
            options=src.options,
            answer=src.answer,
            score=src.score,
            explanation=src.explanation,
            tags=list(src.tags or []),
            bank_id=bank.id,
        ))
    db.commit()
    db.refresh(bank)
    return bank


@router.get("/bank-summary")
def bank_summary(
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user_id),
):
    q_filter = []
    if bank_id:
        q_filter.append(Question.bank_id == bank_id)
    questions = db.query(Question).filter(*q_filter).all()

    type_counts: dict[str, int] = {}
    single_opts: dict[str, int] = {letter: 0 for letter in "ABCDEF"}
    judge_answers: dict[str, int] = {"正确": 0, "错误": 0}
    multiple_total = 0
    multiple_all_select = 0

    for q in questions:
        type_counts[q.type] = type_counts.get(q.type, 0) + 1

        if q.type == "single":
            opts = q.options or []
            ans = q.answer.strip() if q.answer else ""
            if opts and ans:
                try:
                    idx = opts.index(ans)
                    letter = chr(65 + idx)
                    if letter in single_opts:
                        single_opts[letter] += 1
                except ValueError:
                    pass

        elif q.type == "judge":
            norm = q.answer.strip() if q.answer else ""
            if norm.upper() in ("正确", "对", "√", "T"):
                judge_answers["正确"] += 1
            elif norm.upper() in ("错误", "错", "×", "F"):
                judge_answers["错误"] += 1

        elif q.type == "multiple":
            multiple_total += 1
            correct_set = set(normalize_answer(q.answer, "multiple"))
            opt_count = len(q.options) if q.options else 0
            if opt_count > 0 and len(correct_set) == opt_count:
                multiple_all_select += 1

    total = len(questions)
    type_pct = {t: round(c / total * 100, 1) for t, c in type_counts.items()} if total else {}
    single_total = type_counts.get("single", 0)
    single_pct = {k: round(v / single_total * 100, 1) for k, v in single_opts.items()} if single_total else {}
    judge_total = type_counts.get("judge", 0)
    judge_pct = {k: round(v / judge_total * 100, 1) for k, v in judge_answers.items()} if judge_total else {}
    multiple_all_pct = round(multiple_all_select / multiple_total * 100, 1) if multiple_total else 0.0

    return {
        "type_counts": type_counts,
        "type_percentages": type_pct,
        "single_option_counts": single_opts,
        "single_option_percentages": single_pct,
        "judge_counts": judge_answers,
        "judge_percentages": judge_pct,
        "multiple_total": multiple_total,
        "multiple_all_select": multiple_all_select,
        "multiple_all_select_percentage": multiple_all_pct,
    }


from pydantic import BaseModel, Field


class PracticeAnswerItem(BaseModel):
    question_id: int
    user_answer: Any
    # Kept as an optional compatibility field. The server always recalculates it.
    correct: bool | None = None


class PracticeRecord(BaseModel):
    bank_id: int | None = None
    event_id: str | None = Field(None, min_length=1, max_length=128)
    answers: list[PracticeAnswerItem] = Field(..., min_length=1)


class PracticeMistake(BaseModel):
    question_id: int
    user_answer: Any


@router.post("/record-practice-attempt", status_code=status.HTTP_204_NO_CONTENT)
def record_practice_attempt(
    body: PracticeRecord,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """Record a full practice attempt (all answers, correct + wrong)."""
    if body.event_id:
        existing = db.query(PracticeAttempt.id).filter(
            PracticeAttempt.user_id == user_id,
            PracticeAttempt.event_id == body.event_id,
        ).first()
        if existing:
            return Response(status_code=status.HTTP_204_NO_CONTENT)

    question_ids = [a.question_id for a in body.answers]
    if len(question_ids) != len(set(question_ids)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Duplicate question IDs are not allowed")

    questions = {
        q.id: q
        for q in db.query(Question).filter(Question.id.in_(question_ids)).all()
    }
    missing = [qid for qid in question_ids if qid not in questions]
    if missing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Question not found: {missing[0]}")
    if body.bank_id is not None:
        mismatched = [qid for qid in question_ids if questions[qid].bank_id != body.bank_id]
        if mismatched:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Question does not belong to the selected bank")

    answers_dict = {}
    correct_count = 0
    question_snapshot = []
    bank = db.query(QuestionBank).filter(QuestionBank.id == body.bank_id).first() if body.bank_id is not None else None
    bank_names = {item.id: item.name for item in db.query(QuestionBank).all()}
    for a in body.answers:
        question = questions[a.question_id]
        correct = is_correct_answer(a.user_answer, question.answer, question.type)
        answers_dict[str(a.question_id)] = a.user_answer
        if correct:
            correct_count += 1
        question_snapshot.append({
            "id": question.id,
            "type": question.type,
            "content": question.content,
            "options": question.options,
            "answer": question.answer,
            "explanation": question.explanation,
            "score": question.score or 1,
            "tags": list(question.tags or []),
            "bank_id": question.bank_id,
            "bank_name": bank_names.get(question.bank_id) or (bank.name if bank and bank.id == question.bank_id else None),
            "user_answer": a.user_answer,
            "correct": correct,
        })
    pa = PracticeAttempt(
        user_id=user_id,
        user_id_snapshot=user_id,
        username_snapshot=db.query(User.username).filter(User.id == user_id).scalar(),
        bank_id=body.bank_id,
        bank_id_snapshot=body.bank_id,
        bank_name_snapshot=bank.name if bank else None,
        event_id=body.event_id,
        answers=answers_dict,
        question_snapshot=question_snapshot,
        correct_count=correct_count,
        total_count=len(body.answers),
    )
    db.add(pa)
    # Keep practice history and the shared wrong-question state in one
    # transaction. This also removes the frontend's two-request race.
    for a in body.answers:
        question = questions[a.question_id]
        if is_correct_answer(a.user_answer, question.answer, question.type):
            continue
        existing_wrong = db.query(Wrong).filter(
            Wrong.user_id == user_id, Wrong.question_id == question.id,
        ).with_for_update().first()
        update_wrong_on_incorrect(user_id, question.id, existing_wrong, db)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if body.event_id and db.query(PracticeAttempt.id).filter(
            PracticeAttempt.user_id == user_id,
            PracticeAttempt.event_id == body.event_id,
        ).first():
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        raise


@router.post("/record-practice-mistakes", status_code=status.HTTP_204_NO_CONTENT)
def record_practice_mistakes(
    body: list[PracticeMistake],
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """Record wrong answers from free practice into the Wrong table."""
    question_ids = [m.question_id for m in body]
    if len(question_ids) != len(set(question_ids)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Duplicate question IDs are not allowed")
    questions = {
        q.id: q
        for q in db.query(Question).filter(Question.id.in_(question_ids)).all()
    }
    missing = [qid for qid in question_ids if qid not in questions]
    if missing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Question not found: {missing[0]}")
    for m in body:
        question = questions[m.question_id]
        if is_correct_answer(m.user_answer, question.answer, question.type):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Answer is correct for question {m.question_id}")

    for m in body:
        existing = db.query(Wrong).filter(
            Wrong.user_id == user_id, Wrong.question_id == m.question_id
        ).with_for_update().first()
        update_wrong_on_incorrect(user_id, m.question_id, existing, db)
    db.commit()
