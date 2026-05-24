from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from datetime import datetime, timezone

from app.core.database import get_db
from app.core.security import get_current_user_id, require_admin
from app.models.question import Question
from app.models.attempt import Attempt
from app.models.wrong import Wrong
from app.models.question_bank import QuestionBank
from app.schemas.question_bank import BankOut
from app.services.answers import is_correct_answer

router = APIRouter(prefix="/analysis", tags=["analysis"])


@router.get("/questions")
def analysis_questions(
    bank_id: int | None = Query(None),
    min_attempts: int = Query(3, ge=1),
    limit: int = Query(50, ge=1, le=200),
    sort: str = Query("difficulty", pattern="^(difficulty|wrongs)$"),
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

    # Reconstruct per-question stats from Attempt.answers
    all_attempts = db.query(Attempt).filter(
        Attempt.answers.isnot(None)
    ).all()

    q_answers = {q.id: q.answer.strip() for q in questions}
    q_type = {q.id: q.type for q in questions}
    q_content = {q.id: q.content for q in questions}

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

    all_attempts = db.query(Attempt).filter(Attempt.answers.isnot(None)).all()
    q_answers = {q.id: q.answer.strip() for q in questions}
    q_type = {q.id: q.type for q in questions}

    correct_count: dict[int, int] = {}
    total_count: dict[int, int] = {}
    total_attempts = 0
    active_users = set()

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


class PracticeMistake(BaseModel):
    question_id: int
    user_answer: str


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
        if existing:
            existing.wrong_count += 1
            existing.last_attempt = datetime.now(timezone.utc)
        else:
            db.add(Wrong(user_id=user_id, question_id=m.question_id))
    db.commit()
