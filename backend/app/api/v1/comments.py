from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import desc

from app.core.database import get_db
from app.core.security import get_current_user, require_admin
from app.models.question_comment import QuestionComment
from app.models.question import Question
from app.models.attempt import Attempt
from app.models.user import User
from app.schemas.comment import CommentCreate, CommentOut

router = APIRouter(prefix="/questions/{question_id}/comments", tags=["comments"])


def _can_see_comments(user_id: int, question_id: int, db: Session) -> bool:
    """User can see comments if they've answered this question in any exam."""
    attempts = db.query(Attempt).filter(
        Attempt.user_id == user_id
    ).all()
    for a in attempts:
        if a.answers and str(question_id) in a.answers:
            return True
    return False


@router.get("", response_model=list[CommentOut])
def list_comments(
    question_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")

    comments = (
        db.query(QuestionComment)
        .filter(QuestionComment.question_id == question_id)
        .order_by(QuestionComment.created_at.asc())
        .all()
    )
    # Attach username
    user_ids = list(set(c.user_id for c in comments))
    users = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    return [
        CommentOut(
            id=c.id,
            question_id=c.question_id,
            user_id=c.user_id,
            username=users[c.user_id].username if c.user_id in users else "Unknown",
            content=c.content,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in comments
    ]


@router.post("", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
def create_comment(
    question_id: int,
    body: CommentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")

    if not _can_see_comments(current_user.id, question_id, db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must answer this question before commenting",
        )

    comment = QuestionComment(
        question_id=question_id,
        user_id=current_user.id,
        content=body.content,
    )
    db.add(comment)
    db.commit()
    db.refresh(comment)
    return CommentOut(
        id=comment.id,
        question_id=comment.question_id,
        user_id=comment.user_id,
        username=current_user.username,
        content=comment.content,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


@router.delete("/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(
    question_id: int,
    comment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    comment = db.query(QuestionComment).filter(
        QuestionComment.id == comment_id,
        QuestionComment.question_id == question_id,
    ).first()
    if not comment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    if current_user.role != "admin" and comment.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to delete this comment")
    db.delete(comment)
    db.commit()
