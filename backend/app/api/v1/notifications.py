from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import and_, func, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user_id, require_admin
from app.models.announcement import Announcement, AnnouncementRead
from app.models.notification import Notification
from app.models.user import User
from app.schemas.notification import (
    AnnouncementCreate,
    AnnouncementOut,
    NotificationFeedItem,
    NotificationFeedOut,
    NotificationOut,
)

router = APIRouter(tags=["notifications"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_expiry(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _active_announcement_join(user_id: int):
    return and_(
        AnnouncementRead.announcement_id == Announcement.id,
        AnnouncementRead.user_id == user_id,
    )


def _active_announcement_rows(db: Session, user_id: int, limit: int):
    now = _now()
    return (
        db.query(Announcement, AnnouncementRead.read_at)
        .outerjoin(AnnouncementRead, _active_announcement_join(user_id))
        .filter(
            Announcement.published_at <= now,
            or_(Announcement.expires_at.is_(None), Announcement.expires_at > now),
        )
        .order_by(Announcement.published_at.desc(), Announcement.id.desc())
        .limit(limit)
        .all()
    )


def _announcement_item(announcement: Announcement, read_at: datetime | None) -> NotificationFeedItem:
    return NotificationFeedItem(
        id=announcement.id,
        kind="announcement",
        type="system_announcement",
        title=announcement.title,
        content=announcement.content,
        level=announcement.level,
        created_at=announcement.published_at,
        read=read_at is not None,
    )


def _unread_count(db: Session, user_id: int) -> int:
    personal_count = db.query(func.count(Notification.id)).filter(
        Notification.user_id == user_id,
        Notification.read_at.is_(None),
    ).scalar() or 0
    now = _now()
    announcement_count = db.query(func.count(Announcement.id)).outerjoin(
        AnnouncementRead, _active_announcement_join(user_id),
    ).filter(
        Announcement.published_at <= now,
        or_(Announcement.expires_at.is_(None), Announcement.expires_at > now),
        AnnouncementRead.announcement_id.is_(None),
    ).scalar() or 0
    return int(personal_count + announcement_count)


@router.get("/notifications", response_model=list[NotificationOut])
def list_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=100),
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    query = db.query(Notification).filter(Notification.user_id == user_id)
    if unread_only:
        query = query.filter(Notification.read_at.is_(None))
    return query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).all()


@router.get("/notifications/feed", response_model=NotificationFeedOut)
def notification_feed(
    limit: int = Query(20, ge=1, le=100),
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    personal = db.query(Notification).filter(
        Notification.user_id == user_id,
    ).order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).all()
    announcements = _active_announcement_rows(db, user_id, limit)

    items = [
        NotificationFeedItem(
            id=item.id,
            kind="notification",
            type=item.type,
            title=item.title,
            content=item.content,
            related_type=item.related_type,
            related_id=item.related_id,
            link=item.link,
            created_at=item.created_at,
            read=item.read_at is not None,
        )
        for item in personal
    ]
    items.extend(_announcement_item(announcement, read_at) for announcement, read_at in announcements)
    items.sort(key=lambda item: item.created_at, reverse=True)
    return NotificationFeedOut(items=items[:limit], unread_count=_unread_count(db, user_id))


@router.get("/notifications/unread-count")
def notification_unread_count(
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    return {"count": _unread_count(db, user_id)}


@router.post("/notifications/read-all", status_code=status.HTTP_204_NO_CONTENT)
def mark_all_notifications_read(
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    db.query(Notification).filter(
        Notification.user_id == user_id,
        Notification.read_at.is_(None),
    ).update({Notification.read_at: _now()}, synchronize_session=False)

    # Announcements are shared records, so their read state lives in the
    # per-user join table. Mark every currently visible announcement read as
    # well; this keeps the button's "all read" behavior consistent with the
    # combined feed.
    now = _now()
    announcement_ids = [announcement_id for (announcement_id,) in db.query(Announcement.id).filter(
        Announcement.published_at <= now,
        or_(Announcement.expires_at.is_(None), Announcement.expires_at > now),
    ).all()]
    if announcement_ids:
        db.execute(insert(AnnouncementRead).values([
            {"announcement_id": announcement_id, "user_id": user_id, "read_at": now}
            for announcement_id in announcement_ids
        ]).on_conflict_do_nothing())
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/notifications/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_notification_read(
    notification_id: int,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    notification = db.query(Notification).filter(
        Notification.id == notification_id,
        Notification.user_id == user_id,
    ).first()
    if not notification:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    if notification.read_at is None:
        notification.read_at = _now()
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/announcements/{announcement_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_announcement_read(
    announcement_id: int,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    announcement = db.query(Announcement).filter(Announcement.id == announcement_id).first()
    if not announcement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found")
    db.execute(insert(AnnouncementRead).values(
        announcement_id=announcement_id,
        user_id=user_id,
        read_at=_now(),
    ).on_conflict_do_nothing())
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/admin/announcements", response_model=AnnouncementOut, status_code=status.HTTP_201_CREATED)
def create_announcement(
    body: AnnouncementCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    expires_at = _normalize_expiry(body.expires_at)
    if expires_at is not None and expires_at <= _now():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="expires_at must be in the future")
    announcement = Announcement(
        title=body.title.strip(),
        content=body.content.strip(),
        level=body.level,
        expires_at=expires_at,
        created_by=admin.id,
        published_at=_now(),
    )
    db.add(announcement)
    db.commit()
    db.refresh(announcement)
    return AnnouncementOut(
        id=announcement.id,
        title=announcement.title,
        content=announcement.content,
        level=announcement.level,
        published_at=announcement.published_at,
        expires_at=announcement.expires_at,
        created_by=announcement.created_by,
        created_by_name=admin.username,
    )


@router.get("/admin/announcements", response_model=list[AnnouncementOut])
def list_admin_announcements(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    rows = db.query(Announcement, User.username).outerjoin(
        User, Announcement.created_by == User.id,
    ).order_by(Announcement.published_at.desc(), Announcement.id.desc()).all()
    return [
        AnnouncementOut(
            id=announcement.id,
            title=announcement.title,
            content=announcement.content,
            level=announcement.level,
            published_at=announcement.published_at,
            expires_at=announcement.expires_at,
            created_by=announcement.created_by,
            created_by_name=username,
        )
        for announcement, username in rows
    ]
