from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from app.core.database import get_db
from app.core.security import get_current_user, require_admin
from app.models.knowledge_supplement import KnowledgeSupplement
from app.models.question import Question
from app.models.user import User
from app.schemas.supplement import SupplementCreate, SupplementOut, SupplementReview

router = APIRouter(tags=["supplements"])


@router.post("/questions/{question_id}/supplements", response_model=SupplementOut, status_code=status.HTTP_201_CREATED)
def create_supplement(
    question_id: int,
    body: SupplementCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")

    existing = db.query(KnowledgeSupplement).filter(
        KnowledgeSupplement.question_id == question_id,
        KnowledgeSupplement.user_id == current_user.id,
    ).first()

    if existing:
        existing.content = body.content
        existing.status = "pending"
        existing.reviewed_at = None
        existing.reviewer_id = None
        db.commit()
        db.refresh(existing)
        sup = existing
    else:
        sup = KnowledgeSupplement(
            question_id=question_id, user_id=current_user.id,
            content=body.content, status="pending",
        )
        db.add(sup)
        db.commit()
        db.refresh(sup)

    return SupplementOut(
        id=sup.id, question_id=sup.question_id, user_id=sup.user_id,
        username=current_user.username, content=sup.content,
        status=sup.status, created_at=sup.created_at, reviewed_at=sup.reviewed_at,
    )


@router.get("/questions/{question_id}/my-supplement")
def get_my_supplement(
    question_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sup = db.query(KnowledgeSupplement).filter(
        KnowledgeSupplement.question_id == question_id,
        KnowledgeSupplement.user_id == current_user.id,
    ).first()
    if not sup:
        return None
    user = db.query(User).filter(User.id == sup.user_id).first()
    return SupplementOut(
        id=sup.id, question_id=sup.question_id, user_id=sup.user_id,
        username=user.username if user else "Unknown",
        content=sup.content, status=sup.status,
        created_at=sup.created_at, reviewed_at=sup.reviewed_at,
    )


@router.get("/admin/supplements", response_model=list[SupplementOut])
def list_pending_supplements(
    status: str = Query("pending", pattern=r"^(pending|approved|rejected)$"),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    supplements = (
        db.query(KnowledgeSupplement)
        .filter(KnowledgeSupplement.status == status)
        .order_by(KnowledgeSupplement.created_at.desc())
        .all()
    )
    user_ids = set(s.user_id for s in supplements)
    users = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    return [
        SupplementOut(
            id=s.id, question_id=s.question_id, user_id=s.user_id,
            username=users[s.user_id].username if s.user_id in users else "Unknown",
            content=s.content, status=s.status,
            created_at=s.created_at, reviewed_at=s.reviewed_at,
        )
        for s in supplements
    ]


@router.patch("/supplements/{supplement_id}", response_model=SupplementOut)
def review_supplement(
    supplement_id: int,
    body: SupplementReview,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    sup = db.query(KnowledgeSupplement).filter(KnowledgeSupplement.id == supplement_id).first()
    if not sup:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Supplement not found")

    sup.status = body.status
    if body.content is not None:
        sup.content = body.content
    sup.reviewed_at = datetime.now(timezone.utc)
    sup.reviewer_id = admin.id

    if body.status == "approved":
        question = db.query(Question).filter(Question.id == sup.question_id).first()
        if not question:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
        question.explanation = sup.content

    db.commit()
    db.refresh(sup)

    submitter = db.query(User).filter(User.id == sup.user_id).first()
    return SupplementOut(
        id=sup.id, question_id=sup.question_id, user_id=sup.user_id,
        username=submitter.username if submitter else "Unknown",
        content=sup.content, status=sup.status,
        created_at=sup.created_at, reviewed_at=sup.reviewed_at,
    )
