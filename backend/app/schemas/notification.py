from datetime import datetime

from pydantic import BaseModel, Field


class NotificationOut(BaseModel):
    id: int
    type: str
    title: str
    content: str
    related_type: str | None = None
    related_id: int | None = None
    link: str | None = None
    read_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class NotificationFeedItem(BaseModel):
    id: int
    kind: str
    type: str
    title: str
    content: str
    level: str | None = None
    related_type: str | None = None
    related_id: int | None = None
    link: str | None = None
    created_at: datetime
    read: bool


class NotificationFeedOut(BaseModel):
    items: list[NotificationFeedItem]
    unread_count: int


class AnnouncementCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1, max_length=10000)
    level: str = Field("info", pattern=r"^(info|success|warning|danger)$")
    expires_at: datetime | None = None


class AnnouncementOut(BaseModel):
    id: int
    title: str
    content: str
    level: str
    published_at: datetime
    expires_at: datetime | None = None
    created_by: int | None = None
    created_by_name: str | None = None
    read: bool = False

    model_config = {"from_attributes": True}
