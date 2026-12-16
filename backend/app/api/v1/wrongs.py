from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_password_ready, require_self_or_admin
from app.models.user import User
from app.models.wrong import Wrong
from app.models.question import Question
from app.services.answers import is_correct_answer, update_wrong_on_correct, update_wrong_on_incorrect
from app.services.statistics_cache import invalidate_statistics_cache

router = APIRouter(prefix="/users/{user_id}/wrongs", tags=["wrongs"])


class WrongRetryItem(BaseModel):
    question_id: int
    user_answer: Any


def _get_wrong(user_id: int, question_id: int, db: Session):
    return db.query(Wrong).filter(
        Wrong.user_id == user_id, Wrong.question_id == question_id
    ).with_for_update().first()


@router.get("")
def list_wrongs(
    user_id: int,
    type: str | None = Query(None),
    tag: str | None = Query(None),
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
):
    require_self_or_admin(user_id, current_user)
    wrongs = db.query(Wrong).filter(Wrong.user_id == user_id).all()
    qids = [w.question_id for w in wrongs]
    query = db.query(Question).filter(Question.id.in_(qids))
    if bank_id is not None:
        query = query.filter(Question.bank_id == bank_id)
    questions = query.all()
    if type:
        questions = [q for q in questions if q.type == type]
    if tag:
        questions = [q for q in questions if tag in (q.tags or [])]

    q_map = {q.id: q for q in questions}
    w_map = {w.question_id: w for w in wrongs}
    result = []
    for qid in qids:
        q = q_map.get(qid)
        w = w_map.get(qid)
        if q and w:
            result.append({
                "id": q.id,
                "type": q.type,
                "content": q.content,
                "options": q.options,
                "answer": q.answer,
                "tags": q.tags,
                "bank_id": q.bank_id,
                "wrong_count": w.wrong_count,
                "last_attempt": w.last_attempt.isoformat() if w.last_attempt else None,
                "streak": w.streak,
                "mastered": w.mastered,
            })
    return result


@router.post("/retry")
def retry_wrongs(
    user_id: int,
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
):
    require_self_or_admin(user_id, current_user)
    wrongs = db.query(Wrong).filter(Wrong.user_id == user_id, Wrong.mastered == False).all()
    qids = [w.question_id for w in wrongs]
    query = db.query(Question).filter(Question.id.in_(qids))
    if bank_id is not None:
        query = query.filter(Question.bank_id == bank_id)
    return query.all()


@router.post("/retry-submit", status_code=status.HTTP_200_OK)
def retry_submit_wrongs(
    user_id: int,
    body: list[WrongRetryItem],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
):
    require_self_or_admin(user_id, current_user)
    qids = [item.question_id for item in body]
    if len(qids) != len(set(qids)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Duplicate question IDs are not allowed")
    questions = {q.id: q for q in db.query(Question).filter(Question.id.in_(qids)).all()}
    missing = [qid for qid in qids if qid not in questions]
    if missing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Question not found: {missing[0]}")

    results = []
    for item in body:
        qid = item.question_id
        ua = item.user_answer
        q = questions[qid]
        correct = is_correct_answer(ua, q.answer, q.type)
        wrong_record = _get_wrong(user_id, qid, db)
        if correct:
            update_wrong_on_correct(user_id, qid, wrong_record, db)
        else:
            update_wrong_on_incorrect(user_id, qid, wrong_record, db)
        results.append({"question_id": qid, "correct": correct})

    db.commit()
    invalidate_statistics_cache(user_id)
    return {"results": results}


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def clear_wrongs(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
):
    require_self_or_admin(user_id, current_user)
    db.query(Wrong).filter(Wrong.user_id == user_id).delete()
    db.commit()
    invalidate_statistics_cache(user_id)


@router.delete("/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_wrong(
    user_id: int,
    question_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
):
    require_self_or_admin(user_id, current_user)
    w = db.query(Wrong).filter(Wrong.user_id == user_id, Wrong.question_id == question_id).first()
    if not w:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wrong record not found")
    db.delete(w)
    db.commit()
    invalidate_statistics_cache(user_id)
