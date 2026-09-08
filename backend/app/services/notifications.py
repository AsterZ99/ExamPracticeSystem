from app.models.notification import Notification


def create_notification(
    db,
    *,
    user_id: int,
    notification_type: str,
    title: str,
    content: str,
    related_type: str | None = None,
    related_id: int | None = None,
    link: str | None = None,
) -> Notification:
    notification = Notification(
        user_id=user_id,
        type=notification_type,
        title=title,
        content=content,
        related_type=related_type,
        related_id=related_id,
        link=link,
    )
    db.add(notification)
    return notification
