from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_password_ready, require_admin
from app.core.time import now_beijing
from app.models.feedback import Feedback
from app.models.feedback_comment import FeedbackComment
from app.models.user import User
from app.schemas.feedback import FeedbackCommentCreate, FeedbackCommentOut, FeedbackCreate, FeedbackDetailOut, FeedbackOut, FeedbackUpdate
from app.services.notifications import create_notification

router = APIRouter(prefix="/feedback", tags=["feedback"])


def _now() -> datetime:
    return now_beijing()


def _to_out(item: Feedback, comment_count: int | None = None) -> FeedbackOut:
    return FeedbackOut(
        id=item.id,
        user_id=item.user_id,
        username=item.username_snapshot or "已删除用户",
        type=item.type,
        title=item.title,
        description=item.description,
        expected_behavior=item.expected_behavior,
        actual_behavior=item.actual_behavior,
        steps_to_reproduce=item.steps_to_reproduce,
        severity=item.severity,
        status=item.status,
        admin_reply=item.admin_reply,
        reviewed_by=item.reviewed_by,
        reviewed_at=item.reviewed_at,
        created_at=item.created_at,
        updated_at=item.updated_at,
        comment_count=comment_count if comment_count is not None else 0,
    )


def _comment_to_out(comment: FeedbackComment) -> FeedbackCommentOut:
    return FeedbackCommentOut(
        id=comment.id,
        feedback_id=comment.feedback_id,
        user_id=comment.user_id,
        username=comment.username_snapshot,
        content=comment.content,
        created_at=comment.created_at,
    )


@router.post("", response_model=FeedbackOut, status_code=status.HTTP_201_CREATED)
def create_feedback(
    body: FeedbackCreate,
    user: User = Depends(require_password_ready),
    db: Session = Depends(get_db),
):
    item = Feedback(
        user_id=user.id,
        username_snapshot=user.username,
        type=body.type,
        title=body.title.strip(),
        description=body.description.strip(),
        expected_behavior=body.expected_behavior.strip() if body.expected_behavior else None,
        actual_behavior=body.actual_behavior.strip() if body.actual_behavior else None,
        steps_to_reproduce=body.steps_to_reproduce.strip() if body.steps_to_reproduce else None,
        severity=body.severity,
    )
    db.add(item)
    db.flush()
    kind_label = "BUG" if item.type == "bug" else "功能需求"
    for admin in db.query(User).filter(User.role == "admin").all():
        create_notification(
            db,
            user_id=admin.id,
            notification_type="feedback_submitted",
            title="收到新的意见反馈",
            content=f"用户 {user.username} 提交了{kind_label}：{item.title}",
            related_type="feedback",
            related_id=item.id,
            link="/admin/feedback",
        )
    db.commit()
    db.refresh(item)
    return _to_out(item)


@router.get("", response_model=list[FeedbackOut])
def list_feedback(
    status_filter: str | None = Query(None, alias="status", pattern=r"^(pending|in_progress|resolved|rejected)$"),
    feedback_type: str | None = Query(None, alias="type", pattern=r"^(bug|feature)$"),
    user: User = Depends(require_password_ready),
    db: Session = Depends(get_db),
):
    query = db.query(Feedback)
    if status_filter:
        query = query.filter(Feedback.status == status_filter)
    if feedback_type:
        query = query.filter(Feedback.type == feedback_type)
    items = query.order_by(Feedback.created_at.desc(), Feedback.id.desc()).all()
    counts = dict(
        db.query(FeedbackComment.feedback_id, func.count(FeedbackComment.id))
        .filter(FeedbackComment.feedback_id.in_([item.id for item in items]))
        .group_by(FeedbackComment.feedback_id)
        .all()
    ) if items else {}
    return [_to_out(item, counts.get(item.id, 0)) for item in items]


@router.get("/pending-count")
def pending_feedback_count(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return {"count": db.query(Feedback).filter(Feedback.status == "pending").count()}


@router.get("/{feedback_id}", response_model=FeedbackDetailOut)
def get_feedback(feedback_id: int, user: User = Depends(require_password_ready), db: Session = Depends(get_db)):
    item = db.query(Feedback).filter(Feedback.id == feedback_id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="反馈不存在")
    comments = db.query(FeedbackComment).filter(
        FeedbackComment.feedback_id == item.id,
    ).order_by(FeedbackComment.created_at.asc(), FeedbackComment.id.asc()).all()
    result = _to_out(item, len(comments))
    return FeedbackDetailOut(**result.model_dump(), comments=[_comment_to_out(comment) for comment in comments])


@router.post("/{feedback_id}/comments", response_model=FeedbackCommentOut, status_code=status.HTTP_201_CREATED)
def add_feedback_comment(
    feedback_id: int,
    body: FeedbackCommentCreate,
    user: User = Depends(require_password_ready),
    db: Session = Depends(get_db),
):
    item = db.query(Feedback).filter(Feedback.id == feedback_id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="反馈不存在")
    comment = FeedbackComment(
        feedback_id=item.id,
        user_id=user.id,
        username_snapshot=user.username,
        content=body.content.strip(),
    )
    db.add(comment)
    db.flush()
    recipients = set()
    if item.user_id is not None and item.user_id != user.id:
        recipients.add(item.user_id)
    for admin in db.query(User).filter(User.role == "admin", User.id != user.id).all():
        recipients.add(admin.id)
    for recipient_id in recipients:
        create_notification(
            db,
            user_id=recipient_id,
            notification_type="feedback_commented",
            title="反馈有新留言",
            content=f"用户 {user.username} 在《{item.title}》下发表了新留言。",
            related_type="feedback",
            related_id=item.id,
            link="/feedback",
        )
    db.commit()
    db.refresh(comment)
    return _comment_to_out(comment)


@router.patch("/{feedback_id}", response_model=FeedbackOut)
def update_feedback(
    feedback_id: int,
    body: FeedbackUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    item = db.query(Feedback).filter(Feedback.id == feedback_id).with_for_update().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="反馈不存在")
    item.status = body.status
    previous_reply = item.admin_reply
    item.admin_reply = body.admin_reply.strip() if body.admin_reply else None
    item.reviewed_by = admin.id
    item.reviewed_at = _now()
    item.updated_at = _now()
    if item.admin_reply and item.admin_reply != previous_reply:
        db.add(FeedbackComment(
            feedback_id=item.id,
            user_id=admin.id,
            username_snapshot=admin.username,
            content=item.admin_reply,
        ))
    if item.user_id is not None:
        status_label = {"pending": "待处理", "in_progress": "处理中", "resolved": "已解决", "rejected": "已驳回"}[item.status]
        create_notification(
            db,
            user_id=item.user_id,
            notification_type="feedback_updated",
            title="你的反馈有了处理进展",
            content=f"《{item.title}》状态更新为：{status_label}。" + (f" 管理员回复：{item.admin_reply}" if item.admin_reply else ""),
            related_type="feedback",
            related_id=item.id,
            link="/feedback",
        )
    db.commit()
    db.refresh(item)
    return _to_out(item)
