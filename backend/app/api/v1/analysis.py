import json

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session
from sqlalchemy import func, desc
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
from app.services.answers import is_correct_answer, update_wrong_on_incorrect

router = APIRouter(prefix="/analysis", tags=["analysis"])


def _iter_answer_items(answers: dict | None):
    for qid_str, user_answer in (answers or {}).items():
        try:
            yield int(qid_str), user_answer
        except (ValueError, TypeError):
            continue


def _snapshot_map(snapshot: Any) -> dict[int, dict[str, Any]]:
    if not isinstance(snapshot, list):
        return {}
    result: dict[int, dict[str, Any]] = {}
    for item in snapshot:
        if not isinstance(item, dict):
            continue
        try:
            result[int(item["id"])] = item
        except (KeyError, TypeError, ValueError):
            continue
    return result


def _historical_answer(
    qid: int,
    fallback_answer: Any,
    fallback_type: str,
    snapshot: dict[int, dict[str, Any]],
) -> tuple[Any, str]:
    item = snapshot.get(qid)
    if not item:
        return fallback_answer, fallback_type
    question_type = item.get("type")
    return item.get("answer", fallback_answer), question_type if isinstance(question_type, str) else fallback_type


def _is_historically_correct(
    qid: int,
    user_answer: Any,
    fallback_answer: Any,
    fallback_type: str,
    snapshot: dict[int, dict[str, Any]],
) -> bool:
    item = snapshot.get(qid)
    if item and isinstance(item.get("correct"), bool):
        return item["correct"]
    answer, question_type = _historical_answer(qid, fallback_answer, fallback_type, snapshot)
    return is_correct_answer(user_answer, answer, question_type)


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
    q_filter = []
    if bank_id:
        q_filter.append(Question.bank_id == bank_id)
    questions = db.query(Question).filter(*q_filter).all()
    q_ids = [q.id for q in questions]
    if not q_ids:
        return []

    q_answers = {q.id: q.answer.strip() for q in questions}
    q_type = {q.id: q.type for q in questions}
    correct_count: dict[int, int] = {}
    total_count: dict[int, int] = {}
    wrong_users: dict[int, set[int]] = {}

    # Count exam attempts
    all_attempts = db.query(Attempt).filter(Attempt.answers.isnot(None)).all()
    for att in all_attempts:
        answers = att.answers or {}
        snapshot = _snapshot_map(att.question_snapshot)
        for str_qid, user_answer in answers.items():
            try:
                qid = int(str_qid)
            except (ValueError, TypeError):
                continue
            if qid not in q_answers:
                continue
            total_count[qid] = total_count.get(qid, 0) + 1
            if _is_historically_correct(qid, user_answer, q_answers[qid], q_type[qid], snapshot):
                correct_count[qid] = correct_count.get(qid, 0) + 1
            else:
                wrong_users.setdefault(qid, set()).add(att.user_id)

    # Count practice attempts
    all_practice = db.query(PracticeAttempt).all()
    for pa in all_practice:
        answers = pa.answers or {}
        for str_qid, user_answer in answers.items():
            try:
                qid = int(str_qid)
            except (ValueError, TypeError):
                continue
            if qid not in q_answers:
                continue
            total_count[qid] = total_count.get(qid, 0) + 1
            if is_correct_answer(user_answer, q_answers[qid], q_type[qid]):
                correct_count[qid] = correct_count.get(qid, 0) + 1
            else:
                wrong_users.setdefault(qid, set()).add(pa.user_id)

    result = []
    for q in questions:
        tc = total_count.get(q.id, 0)
        if tc < min_attempts:
            continue
        cc = correct_count.get(q.id, 0)
        ic = tc - cc
        uuw = len(wrong_users.get(q.id, set()))
        result.append({
            "question_id": q.id,
            "content": q.content,
            "type": q.type,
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
    q_filter = []
    if bank_id:
        q_filter.append(Question.bank_id == bank_id)

    questions = db.query(Question).filter(*q_filter).all()
    q_ids = [q.id for q in questions]
    if not q_ids:
        return {
            "total_questions_attempted": 0,
            "exam_attempts": 0,
            "practice_items": 0,
            "total_users_active": 0,
            "overall_correct_rate": 0,
            "worst_questions": [],
            "most_wrong_questions": [],
        }

    q_answers = {q.id: q.answer.strip() for q in questions}
    q_type = {q.id: q.type for q in questions}

    correct_count: dict[int, int] = {}
    total_count: dict[int, int] = {}
    type_stats: dict[str, dict[str, int]] = {}
    exam_attempts = 0
    practice_items = 0
    active_users = set()
    wrong_users: dict[int, set[int]] = {}

    # Count exam attempts
    all_attempts = db.query(Attempt).filter(Attempt.answers.isnot(None)).all()
    for att in all_attempts:
        answers = att.answers or {}
        if not answers:
            continue
        has_match = False
        snapshot = _snapshot_map(att.question_snapshot)
        for str_qid, user_answer in answers.items():
            try:
                qid = int(str_qid)
            except (ValueError, TypeError):
                continue
            if qid not in q_answers:
                continue
            has_match = True
            snapshot_question = snapshot.get(qid)
            qt = snapshot_question.get("type") if snapshot_question else q_type[qid]
            if not isinstance(qt, str):
                qt = q_type[qid]
            if qt not in type_stats:
                type_stats[qt] = {"total": 0, "correct": 0}
            type_stats[qt]["total"] += 1
            total_count[qid] = total_count.get(qid, 0) + 1
            if _is_historically_correct(qid, user_answer, q_answers[qid], q_type[qid], snapshot):
                correct_count[qid] = correct_count.get(qid, 0) + 1
                type_stats[qt]["correct"] += 1
            else:
                wrong_users.setdefault(qid, set()).add(att.user_id)
        if has_match:
            exam_attempts += 1
            active_users.add(att.user_id)

    # Count practice attempts
    all_practice = db.query(PracticeAttempt).all()
    for pa in all_practice:
        answers = pa.answers or {}
        if not answers:
            continue
        has_match = False
        for str_qid, user_answer in answers.items():
            try:
                qid = int(str_qid)
            except (ValueError, TypeError):
                continue
            if qid not in q_answers:
                continue
            has_match = True
            qt = q_type[qid]
            practice_items += 1
            if qt not in type_stats:
                type_stats[qt] = {"total": 0, "correct": 0}
            type_stats[qt]["total"] += 1
            total_count[qid] = total_count.get(qid, 0) + 1
            if is_correct_answer(user_answer, q_answers[qid], qt):
                correct_count[qid] = correct_count.get(qid, 0) + 1
                type_stats[qt]["correct"] += 1
            else:
                wrong_users.setdefault(qid, set()).add(pa.user_id)
        # 与考试侧口径一致：仅当本次练习命中筛选题库的题目时才计入活跃用户
        if has_match:
            active_users.add(pa.user_id)

    total_correct = sum(correct_count.values())
    total_answered = sum(total_count.values())

    worst = []
    most_wrong = []

    for q in questions:
        tc = total_count.get(q.id, 0)
        if tc < 3:
            continue
        cc = correct_count.get(q.id, 0)
        ic = tc - cc  # incorrect count derived from attempts (consistent with correct_rate)
        uuw = len(wrong_users.get(q.id, set()))
        item = {
            "question_id": q.id,
            "content": q.content,
            "type": q.type,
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
        for t, s in sorted(type_stats.items())
    ]

    return {
        "total_questions_attempted": sum(total_count.values()),
        "exam_attempts": exam_attempts,
        "practice_items": practice_items,
        "total_users_active": len(active_users),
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

    # 1. User activity ranking (top 20), counted by answered questions.
    users = db.query(User).all()
    exam_rows = (
        db.query(Attempt.user_id, Attempt.answers, Attempt.score)
        .filter(Attempt.answers.isnot(None))
        .all()
    )
    practice_rows = db.query(PracticeAttempt.user_id, PracticeAttempt.total_count).all()

    activity_map = {
        user.id: {"user_id": user.id, "username": user.username, "attempt_count": 0, "total_score": 0}
        for user in users
    }
    for row in exam_rows:
        if row.user_id not in activity_map:
            continue
        activity_map[row.user_id]["attempt_count"] += len(row.answers or {})
        activity_map[row.user_id]["total_score"] += row.score or 0
    for row in practice_rows:
        if row.user_id not in activity_map:
            continue
        activity_map[row.user_id]["attempt_count"] += row.total_count or 0

    user_activity = sorted(
        activity_map.values(),
        key=lambda item: (-item["attempt_count"], item["user_id"]),
    )[:20]

    # 2. Bank usage
    banks = db.query(QuestionBank).order_by(QuestionBank.sort_order, QuestionBank.id).all()
    bank_usage = []

    # Pre-fetch all attempts once (avoid N+1)
    all_attempts_for_bank = db.query(Attempt).filter(
        Attempt.answers.isnot(None)
    ).all()

    for bank in banks:
        q_ids = [q.id for q in db.query(Question.id).filter(Question.bank_id == bank.id).all()]
        q_id_set = set(q_ids)
        count = 0
        if q_ids:
            for att in all_attempts_for_bank:
                answers = att.answers or {}
                for str_qid in answers:
                    try:
                        if int(str_qid) in q_id_set:
                            count += 1
                    except (ValueError, TypeError):
                        continue
            count += db.query(func.coalesce(func.sum(PracticeAttempt.total_count), 0)).filter(
                PracticeAttempt.bank_id == bank.id
            ).scalar() or 0
        bank_usage.append({"bank_id": bank.id, "bank_name": bank.name, "attempt_count": count})

    # 3. Recent submissions (latest 20)
    recent_attempts = (
        db.query(Attempt, User.username)
        .join(User, Attempt.user_id == User.id)
        .order_by(Attempt.timestamp.desc())
        .limit(20)
        .all()
    )
    recent_submissions = [
        {
            "attempt_id": a.id,
            "user_id": a.user_id,
            "username": username,
            "exam_id": a.exam_id,
            "score": a.score,
            "timestamp": a.timestamp.isoformat() if a.timestamp else None,
        }
        for a, username in recent_attempts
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

    all_attempts = db.query(Attempt).filter(Attempt.answers.isnot(None)).all()
    all_practice = db.query(PracticeAttempt).all()
    q_answers = {q.id: q.answer.strip() for q in questions}
    q_type = {q.id: q.type for q in questions}

    correct_count: dict[int, int] = {}
    total_count: dict[int, int] = {}

    for att in all_attempts:
        snapshot = _snapshot_map(att.question_snapshot)
        for qid, user_answer in _iter_answer_items(att.answers):
            if qid not in q_answers:
                continue
            total_count[qid] = total_count.get(qid, 0) + 1
            if _is_historically_correct(qid, user_answer, q_answers[qid], q_type[qid], snapshot):
                correct_count[qid] = correct_count.get(qid, 0) + 1
    for pa in all_practice:
        for qid, user_answer in _iter_answer_items(pa.answers):
            if qid not in q_answers:
                continue
            total_count[qid] = total_count.get(qid, 0) + 1
            if is_correct_answer(user_answer, q_answers[qid], q_type[qid]):
                correct_count[qid] = correct_count.get(qid, 0) + 1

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
    single_opts: dict[str, int] = {"A": 0, "B": 0, "C": 0, "D": 0}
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
            if norm in ("正确", "对", "√"):
                judge_answers["正确"] += 1
            elif norm in ("错误", "错", "×"):
                judge_answers["错误"] += 1

        elif q.type == "multiple":
            multiple_total += 1
            try:
                correct_set = set(json.loads(q.answer))
            except (json.JSONDecodeError, TypeError):
                continue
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
    for a in body.answers:
        answers_dict[str(a.question_id)] = a.user_answer
        if is_correct_answer(a.user_answer, questions[a.question_id].answer, questions[a.question_id].type):
            correct_count += 1
    pa = PracticeAttempt(
        user_id=user_id,
        bank_id=body.bank_id,
        event_id=body.event_id,
        answers=answers_dict,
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
