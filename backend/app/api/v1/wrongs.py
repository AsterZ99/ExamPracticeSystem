from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_self_or_admin
from app.models.user import User
from app.models.wrong import Wrong
from app.models.question import Question

router = APIRouter(prefix="/users/{user_id}/wrongs", tags=["wrongs"])


@router.get("")
def list_wrongs(
    user_id: int,
    type: str | None = Query(None),
    tag: str | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    require_self_or_admin(user_id, current_user)
    q = db.query(Wrong).filter(Wrong.user_id == user_id)
    wrongs = q.all()
    qids = [w.question_id for w in wrongs]
    questions = db.query(Question).filter(Question.id.in_(qids)).all()
    if type:
        questions = [q for q in questions if q.type == type]
    if tag:
        questions = [q for q in questions if tag in (q.tags or [])]
    return questions


@router.post("/retry")
def retry_wrongs(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    require_self_or_admin(user_id, current_user)
    wrongs = db.query(Wrong).filter(Wrong.user_id == user_id).all()
    qids = [w.question_id for w in wrongs]
    questions = db.query(Question).filter(Question.id.in_(qids)).all()
    return questions


@router.delete("/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_wrong(
    user_id: int,
    question_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    require_self_or_admin(user_id, current_user)
    w = db.query(Wrong).filter(Wrong.user_id == user_id, Wrong.question_id == question_id).first()
    if not w:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wrong record not found")
    db.delete(w)
    db.commit()
