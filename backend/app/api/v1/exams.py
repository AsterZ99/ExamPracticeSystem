from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
import json

from app.core.database import get_db
from app.core.security import get_current_user_id
from app.models.exam import Exam
from app.models.question import Question
from app.models.attempt import Attempt
from app.models.wrong import Wrong
from app.schemas.exam import ExamCreate, ExamOut
from app.schemas.question import QuestionOut
from app.schemas.attempt import AttemptSubmit, AttemptOut, AttemptResult, QuestionResult

router = APIRouter(prefix="/exams", tags=["exams"])


@router.get("", response_model=list[ExamOut])
def list_exams(db: Session = Depends(get_db)):
    return db.query(Exam).order_by(Exam.create_time.desc()).all()


@router.post("", response_model=ExamOut, status_code=status.HTTP_201_CREATED)
def create_exam(body: ExamCreate, db: Session = Depends(get_db)):
    existing = db.query(Question).filter(Question.id.in_(body.question_ids)).count()
    if existing != len(body.question_ids):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Some question IDs do not exist")
    exam = Exam(name=body.name, question_ids=body.question_ids)
    db.add(exam)
    db.commit()
    db.refresh(exam)
    return exam


@router.get("/{exam_id}", response_model=ExamOut)
def get_exam(exam_id: int, db: Session = Depends(get_db)):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    return exam


@router.get("/{exam_id}/questions", response_model=list[QuestionOut])
def get_exam_questions(exam_id: int, db: Session = Depends(get_db)):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    questions = db.query(Question).filter(Question.id.in_(exam.question_ids)).all()
    id_order = {qid: i for i, qid in enumerate(exam.question_ids)}
    questions.sort(key=lambda q: id_order.get(q.id, 0))
    return questions


@router.post("/{exam_id}/submit", response_model=AttemptResult)
def submit_exam(
    exam_id: int,
    body: AttemptSubmit,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")

    questions = db.query(Question).filter(Question.id.in_(exam.question_ids)).all()
    q_map = {q.id: q for q in questions}

    details: list[QuestionResult] = []
    score = 0
    for qid_str, user_answer in body.answers.items():
        qid = int(qid_str)
        question = q_map.get(qid)
        if not question:
            continue
        ua = str(user_answer).strip() if user_answer is not None else ""
        correct = ua == question.answer.strip()
        if correct:
            score += question.score
        else:
            existing = db.query(Wrong).filter(
                Wrong.user_id == user_id, Wrong.question_id == qid
            ).first()
            if existing:
                existing.wrong_count += 1
                existing.last_attempt = __import__("datetime").datetime.now()
            else:
                db.add(Wrong(user_id=user_id, question_id=qid))
        details.append(QuestionResult(
            question_id=qid, correct=correct,
            user_answer=ua, correct_answer=question.answer,
            score=question.score,
        ))

    attempt = Attempt(user_id=user_id, exam_id=exam_id, answers=body.answers, score=score)
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return AttemptResult(attempt_id=attempt.id, score=score, total=len(questions), details=details)


@router.get("/{exam_id}/results", response_model=list[AttemptOut])
def get_results(exam_id: int, db: Session = Depends(get_db)):
    return db.query(Attempt).filter(Attempt.exam_id == exam_id).order_by(Attempt.timestamp.desc()).all()


@router.get("/{exam_id}/rankings")
def get_rankings(exam_id: int, db: Session = Depends(get_db)):
    from app.models.user import User
    results = (
        db.query(Attempt.user_id, Attempt.score, Attempt.timestamp, User.username)
        .join(User, Attempt.user_id == User.id)
        .filter(Attempt.exam_id == exam_id)
        .order_by(Attempt.score.desc(), Attempt.timestamp.asc())
        .all()
    )
    return [
        {"rank": i + 1, "user_id": r.user_id, "username": r.username, "score": r.score, "time": r.timestamp.isoformat()}
        for i, r in enumerate(results)
    ]
