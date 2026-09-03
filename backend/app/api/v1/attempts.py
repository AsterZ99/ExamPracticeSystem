from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.exam_section import ExamSection
from app.models.question import Question
from app.models.user import User
from app.schemas.attempt import AttemptDetailOut, QuestionDetail
from app.services.answers import is_correct_answer

router = APIRouter(prefix="/attempts", tags=["attempts"])


@router.get("/{attempt_id}", response_model=AttemptDetailOut)
def get_attempt_detail(attempt_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    attempt = db.query(Attempt).filter(Attempt.id == attempt_id).first()
    if not attempt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found")
    if current_user.role != "admin" and attempt.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to view this attempt")

    exam = db.query(Exam).filter(Exam.id == attempt.exam_id).first()
    exam_name = exam.name if exam else f"试卷#{attempt.exam_id}"

    sections_map = {}
    if exam:
        sections = db.query(ExamSection).filter(ExamSection.exam_id == exam.id).all()
        sections_map = {s.question_type: s for s in sections}

    qids = []
    for k in (attempt.answers or {}):
        try:
            qids.append(int(k))
        except (ValueError, TypeError):
            pass
    questions = {q.id: q for q in db.query(Question).filter(Question.id.in_(qids)).all()} if qids else {}

    total_score = 0
    details = []
    for qid_str in (attempt.answers or {}):
        try:
            qid = int(qid_str)
        except (ValueError, TypeError):
            continue
        q = questions.get(qid)
        if not q:
            continue
        section = sections_map.get(q.type)
        per_q_score = section.score_per_question if section else (q.score or 1)
        total_score += per_q_score
        raw_user_answer = attempt.answers.get(qid_str, "")
        if isinstance(raw_user_answer, list):
            # 多选题存的是数组，序列化为逗号分隔文本用于展示（判分仍用原始值）
            user_answer = ", ".join(str(item) for item in raw_user_answer)
        else:
            user_answer = str(raw_user_answer).strip()
        correct = is_correct_answer(raw_user_answer, q.answer, q.type)
        details.append(QuestionDetail(
            question_id=qid,
            content=q.content,
            type=q.type,
            options=q.options,
            score=per_q_score,
            user_answer=user_answer,
            correct_answer=q.answer,
            correct=correct,
            explanation=q.explanation,
        ))

    return AttemptDetailOut(
        attempt_id=attempt.id,
        exam_id=attempt.exam_id,
        exam_name=exam_name,
        user_id=attempt.user_id,
        score=attempt.score,
        total=total_score,
        timestamp=attempt.timestamp,
        details=details,
    )
