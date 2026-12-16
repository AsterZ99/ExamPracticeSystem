from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import require_password_ready, require_admin
from app.core.time import now_beijing
from app.models.knowledge_supplement import KnowledgeSupplement
from app.models.question import Question
from app.models.user import User
from app.schemas.supplement import SupplementCreate, SupplementOut, SupplementReview
from app.services.notifications import create_notification
from app.services.statistics_cache import invalidate_statistics_cache

router = APIRouter(tags=["supplements"])


@router.post("/questions/{question_id}/supplements", response_model=SupplementOut, status_code=status.HTTP_201_CREATED)
def create_supplement(
    question_id: int,
    body: SupplementCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")

    existing = db.query(KnowledgeSupplement).filter(
        KnowledgeSupplement.question_id == question_id,
        KnowledgeSupplement.user_id == current_user.id,
    ).first()

    approved_retracted = bool(existing and existing.status == "approved")
    if existing:
        existing.content = body.content
        existing.question_id_snapshot = question_id
        existing.question_content_snapshot = q.content
        existing.username_snapshot = current_user.username
        existing.status = "pending"
        existing.review_comment = None
        existing.reviewed_at = None
        existing.reviewer_id = None
        sup = existing
    else:
        sup = KnowledgeSupplement(
            question_id=question_id, user_id=current_user.id,
            question_id_snapshot=question_id,
            question_content_snapshot=q.content,
            username_snapshot=current_user.username,
            content=body.content, status="pending",
        )
        db.add(sup)

    db.flush()
    admin_ids = db.query(User.id).filter(
        User.role == "admin",
        User.id != current_user.id,
    ).all()
    for (admin_id,) in admin_ids:
        create_notification(
            db,
            user_id=admin_id,
            notification_type="supplement_submitted",
            title="收到新的知识补充",
            content=f"用户 {current_user.username} 提交了题目 #{question_id} 的知识补充，请及时审批。",
            related_type="supplement",
            related_id=sup.id,
            link="/admin/supplements",
        )
    db.commit()
    db.refresh(sup)
    if approved_retracted:
        invalidate_statistics_cache()

    return SupplementOut(
        id=sup.id, question_id=sup.question_id, user_id=sup.user_id,
        username=current_user.username, content=sup.content,
        status=sup.status, review_comment=sup.review_comment,
        created_at=sup.created_at, reviewed_at=sup.reviewed_at,
    )


@router.get("/questions/{question_id}/my-supplement")
def get_my_supplement(
    question_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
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
        username=user.username if user else (sup.username_snapshot or "Unknown"),
        content=sup.content, status=sup.status, review_comment=sup.review_comment,
        created_at=sup.created_at, reviewed_at=sup.reviewed_at,
    )


@router.get("/admin/supplements/pending-count")
def pending_supplement_count(
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    count = db.query(KnowledgeSupplement).filter(
        KnowledgeSupplement.status == "pending",
    ).count()
    return {"count": count}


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
            username=users[s.user_id].username if s.user_id in users else (s.username_snapshot or "Unknown"),
            content=s.content, status=s.status, review_comment=s.review_comment,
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
    # Serialize reviews for the same supplement so two administrators cannot
    # both approve/reject a still-pending row and emit duplicate notifications.
    sup = db.query(KnowledgeSupplement).filter(
        KnowledgeSupplement.id == supplement_id,
    ).with_for_update().first()
    if not sup:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Supplement not found")
    if sup.status != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该知识补充已处理，请用户重新提交后再审批")

    sup.status = body.status
    if body.content is not None:
        sup.content = body.content.strip()
    sup.review_comment = body.review_comment.strip() if body.review_comment else None
    sup.reviewed_at = now_beijing()
    sup.reviewer_id = admin.id

    if body.status == "approved":
        question = db.query(Question).filter(Question.id == sup.question_id).first()
        if question:
            question.explanation = sup.content
            # 知识补充由用户提交、管理员采纳——属人工内容，不是 AI 生成。
            question.explanation_origin = "human"

    if body.status == "approved":
        notification_title = "知识补充已采纳"
        notification_content = f"你提交的题目 #{sup.question_id} 知识补充已被管理员采纳。"
    else:
        notification_title = "知识补充已驳回"
        notification_content = f"你提交的题目 #{sup.question_id} 知识补充未被采纳。"
        if sup.review_comment:
            notification_content += f" 驳回意见：{sup.review_comment}"
    if sup.user_id is not None:
        create_notification(
            db,
            user_id=sup.user_id,
            notification_type="supplement_reviewed",
            title=notification_title,
            content=notification_content,
            related_type="supplement",
            related_id=sup.id,
            link="/browse",
        )

    db.commit()
    db.refresh(sup)

    # Approved supplements are included in the public contribution ranking;
    # evict snapshots only after the review transaction has committed.
    if body.status == "approved":
        invalidate_statistics_cache()

    submitter = db.query(User).filter(User.id == sup.user_id).first() if sup.user_id is not None else None
    return SupplementOut(
        id=sup.id, question_id=sup.question_id, user_id=sup.user_id,
        username=submitter.username if submitter else (sup.username_snapshot or "Unknown"),
        content=sup.content, status=sup.status, review_comment=sup.review_comment,
        created_at=sup.created_at, reviewed_at=sup.reviewed_at,
    )
