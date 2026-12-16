from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import require_password_ready
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.user import User
from app.schemas.attempt import AttemptDetailOut, QuestionDetail
from app.services.answers import is_correct_answer

router = APIRouter(prefix="/attempts", tags=["attempts"])


@router.get("/{attempt_id}", response_model=AttemptDetailOut)
def get_attempt_detail(attempt_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_password_ready)):
    attempt = db.query(Attempt).filter(Attempt.id == attempt_id).first()
    if not attempt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found")
    if current_user.role != "admin" and attempt.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to view this attempt")

    exam = db.query(Exam).filter(Exam.id == attempt.exam_id).first() if attempt.exam_id is not None else None
    exam_name = exam.name if exam else (attempt.exam_name_snapshot or f"试卷#{attempt.exam_id or '已删除'}")

    def make_detail(qid: int, question_data: dict, raw_user_answer) -> QuestionDetail:
        question_type = question_data["type"]
        if raw_user_answer is None:
            user_answer = ""
        elif isinstance(raw_user_answer, list):
            user_answer = ", ".join(str(item) for item in raw_user_answer)
        else:
            user_answer = str(raw_user_answer).strip()
        stored_correct = question_data.get("correct")
        correct = stored_correct if isinstance(stored_correct, bool) else is_correct_answer(
            raw_user_answer, question_data["answer"], question_type,
        )
        raw_score = question_data.get("score")
        max_score = int(raw_score) if raw_score is not None else 1
        score = max_score if correct else 0
        return QuestionDetail(
            question_id=qid,
            content=question_data["content"],
            type=question_type,
            options=question_data.get("options"),
            score=score,
            max_score=max_score,
            user_answer=user_answer,
            correct_answer=question_data["answer"],
            correct=correct,
            explanation=question_data.get("explanation"),
            explanation_origin=question_data.get("explanation_origin"),
        )

    details: list[QuestionDetail] = []
    snapshot = attempt.question_snapshot if isinstance(attempt.question_snapshot, list) else None
    if snapshot is not None:
        for item in snapshot:
            try:
                qid = int(item["id"])
            except (KeyError, TypeError, ValueError):
                continue
            raw_user_answer = item.get("user_answer", (attempt.answers or {}).get(str(qid), ""))
            details.append(make_detail(qid, item, raw_user_answer))
        total_score = attempt.total_score if attempt.total_score is not None else sum(item.max_score for item in details)
    else:
        # Migration 014 backfills all existing rows. If a partially upgraded
        # database is queried before that migration completes, do not fall
        # back to mutable current question data.
        total_score = attempt.total_score if attempt.total_score is not None else attempt.score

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
