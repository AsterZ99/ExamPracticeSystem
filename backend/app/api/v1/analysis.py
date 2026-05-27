from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import func, desc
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


@router.get("/questions")
def analysis_questions(
    bank_id: int | None = Query(None),
    min_attempts: int = Query(3, ge=1),
    limit: int = Query(50, ge=1, le=200),
    sort: str = Query("wrongs", pattern="^(wrongs)$"),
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

    # Count wrong entries per question
    wrong_counts = dict(
        db.query(Wrong.question_id, func.coalesce(func.sum(Wrong.wrong_count), 0))
        .filter(Wrong.question_id.in_(q_ids))
        .group_by(Wrong.question_id)
        .all()
    )
    unique_users_wrong = dict(
        db.query(Wrong.question_id, func.count(func.distinct(Wrong.user_id)))
        .filter(Wrong.question_id.in_(q_ids))
        .group_by(Wrong.question_id)
        .all()
    )

    q_answers = {q.id: q.answer.strip() for q in questions}
    q_type = {q.id: q.type for q in questions}
    q_content = {q.id: q.content for q in questions}

    correct_count: dict[int, int] = {}
    total_count: dict[int, int] = {}

    # Count exam attempts
    all_attempts = db.query(Attempt).filter(Attempt.answers.isnot(None)).all()
    for att in all_attempts:
        answers = att.answers or {}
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

    result = []
    for q in questions:
        tc = total_count.get(q.id, 0)
        if tc < min_attempts:
            continue
        cc = correct_count.get(q.id, 0)
        wc = wrong_counts.get(q.id, 0)
        uuw = unique_users_wrong.get(q.id, 0)
        result.append({
            "question_id": q.id,
            "content": q.content,
            "type": q.type,
            "total_attempts": tc,
            "correct_count": cc,
            "correct_rate": round(cc / tc, 4),
            "wrong_count": wc,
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
            "total_attempts": 0,
            "total_users_active": 0,
            "overall_correct_rate": 0,
            "worst_questions": [],
            "most_wrong_questions": [],
        }

    # Wrong counts
    wrong_counts = dict(
        db.query(Wrong.question_id, func.coalesce(func.sum(Wrong.wrong_count), 0))
        .filter(Wrong.question_id.in_(q_ids))
        .group_by(Wrong.question_id)
        .all()
    )
    unique_users_wrong = dict(
        db.query(Wrong.question_id, func.count(func.distinct(Wrong.user_id)))
        .filter(Wrong.question_id.in_(q_ids))
        .group_by(Wrong.question_id)
        .all()
    )

    q_answers = {q.id: q.answer.strip() for q in questions}
    q_type = {q.id: q.type for q in questions}

    correct_count: dict[int, int] = {}
    total_count: dict[int, int] = {}
    total_attempts = 0
    active_users = set()

    # Count exam attempts
    all_attempts = db.query(Attempt).filter(Attempt.answers.isnot(None)).all()
    for att in all_attempts:
        answers = att.answers or {}
        if not answers:
            continue
        total_attempts += 1
        active_users.add(att.user_id)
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

    # Count practice attempts
    all_practice = db.query(PracticeAttempt).all()
    for pa in all_practice:
        answers = pa.answers or {}
        if not answers:
            continue
        total_attempts += 1
        active_users.add(pa.user_id)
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

    total_correct = sum(correct_count.values())
    total_answered = sum(total_count.values())

    worst = []
    most_wrong = []

    for q in questions:
        tc = total_count.get(q.id, 0)
        if tc < 3:
            continue
        cc = correct_count.get(q.id, 0)
        wc = wrong_counts.get(q.id, 0)
        uuw = unique_users_wrong.get(q.id, 0)
        item = {
            "question_id": q.id,
            "content": q.content[:80],
            "type": q.type,
            "total_attempts": tc,
            "correct_rate": round(cc / tc, 4),
            "wrong_count": wc,
            "unique_users_wrong": uuw,
        }
        worst.append(item)
        most_wrong.append(item)

    worst.sort(key=lambda r: r["correct_rate"])
    most_wrong.sort(key=lambda r: -r["wrong_count"])

    return {
        "total_questions_attempted": len([q for q in questions if total_count.get(q.id, 0) > 0]),
        "total_attempts": total_attempts,
        "total_users_active": len(active_users),
        "overall_correct_rate": round(total_correct / total_answered, 4) if total_answered else 0,
        "worst_questions": worst[:10],
        "most_wrong_questions": most_wrong[:10],
    }


@router.get("/admin-dashboard")
def admin_dashboard(
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """Admin operational dashboard: user activity, bank usage, type accuracy, recent submissions."""

    # 1. User activity ranking (top 20)
    user_activity = (
        db.query(
            User.id,
            User.username,
            func.count(Attempt.id).label("attempt_count"),
            func.coalesce(func.sum(Attempt.score), 0).label("total_score"),
        )
        .join(Attempt, Attempt.user_id == User.id, isouter=True)
        .group_by(User.id, User.username)
        .order_by(desc("attempt_count"))
        .limit(20)
        .all()
    )

    # 2. Bank usage
    banks = db.query(QuestionBank).all()
    bank_usage = []
    for bank in banks:
        q_ids = [q.id for q in db.query(Question.id).filter(Question.bank_id == bank.id).all()]
        count = 0
        if q_ids:
            attempts_with_bank = db.query(Attempt).filter(
                Attempt.answers.isnot(None)
            ).all()
            for att in attempts_with_bank:
                answers = att.answers or {}
                for str_qid in answers:
                    try:
                        if int(str_qid) in q_ids:
                            count += 1
                            break
                    except (ValueError, TypeError):
                        continue
        bank_usage.append({"bank_id": bank.id, "bank_name": bank.name, "attempt_count": count})

    # 3. Per-type accuracy
    all_attempts = db.query(Attempt).filter(Attempt.answers.isnot(None)).all()
    type_stats: dict[str, dict[str, int]] = {}
    for att in all_attempts:
        answers = att.answers or {}
        for str_qid, user_answer in answers.items():
            try:
                qid = int(str_qid)
            except (ValueError, TypeError):
                continue
            q = db.query(Question).filter(Question.id == qid).first()
            if not q:
                continue
            t = q.type
            if t not in type_stats:
                type_stats[t] = {"total": 0, "correct": 0}
            type_stats[t]["total"] += 1
            if is_correct_answer(user_answer, q.answer.strip(), t):
                type_stats[t]["correct"] += 1

    type_labels = {"single": "单选题", "multiple": "多选题", "judge": "判断题", "fill": "填空题", "essay": "简答题"}
    type_accuracy = [
        {
            "type": t,
            "label": type_labels.get(t, t),
            "total": stats["total"],
            "correct": stats["correct"],
            "correct_rate": round(stats["correct"] / stats["total"], 4) if stats["total"] else 0,
        }
        for t, stats in sorted(type_stats.items())
    ]

    # 4. Recent submissions (latest 20)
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
        "user_activity": [
            {"user_id": u.id, "username": u.username, "attempt_count": u.attempt_count, "total_score": u.total_score}
            for u in user_activity
        ],
        "bank_usage": bank_usage,
        "type_accuracy": type_accuracy,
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
    q_answers = {q.id: q.answer.strip() for q in questions}
    q_type = {q.id: q.type for q in questions}

    correct_count: dict[int, int] = {}
    total_count: dict[int, int] = {}

    for att in all_attempts:
        answers = att.answers or {}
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

    bank = QuestionBank(
        name=name,
        description=description,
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
    db.commit()
    db.refresh(bank)
    return bank


from pydantic import BaseModel


class PracticeAnswerItem(BaseModel):
    question_id: int
    user_answer: str
    correct: bool


class PracticeRecord(BaseModel):
    bank_id: int | None = None
    answers: list[PracticeAnswerItem]


class PracticeMistake(BaseModel):
    question_id: int
    user_answer: str


@router.post("/record-practice-attempt", status_code=status.HTTP_204_NO_CONTENT)
def record_practice_attempt(
    body: PracticeRecord,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """Record a full practice attempt (all answers, correct + wrong)."""
    answers_dict = {}
    correct_count = 0
    for a in body.answers:
        answers_dict[str(a.question_id)] = a.user_answer
        if a.correct:
            correct_count += 1
    pa = PracticeAttempt(
        user_id=user_id,
        bank_id=body.bank_id,
        answers=answers_dict,
        correct_count=correct_count,
        total_count=len(body.answers),
    )
    db.add(pa)
    db.commit()


@router.post("/record-practice-mistakes", status_code=status.HTTP_204_NO_CONTENT)
def record_practice_mistakes(
    body: list[PracticeMistake],
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    """Record wrong answers from free practice into the Wrong table."""
    for m in body:
        existing = db.query(Wrong).filter(
            Wrong.user_id == user_id, Wrong.question_id == m.question_id
        ).first()
        update_wrong_on_incorrect(user_id, m.question_id, existing, db)
    db.commit()
