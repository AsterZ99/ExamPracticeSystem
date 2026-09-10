from datetime import datetime

from pydantic import BaseModel, Field


class FeedbackCreate(BaseModel):
    type: str = Field(..., pattern=r"^(bug|feature)$")
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=10000)
    expected_behavior: str | None = Field(None, max_length=5000)
    actual_behavior: str | None = Field(None, max_length=5000)
    steps_to_reproduce: str | None = Field(None, max_length=5000)
    severity: str = Field("medium", pattern=r"^(low|medium|high|critical)$")


class FeedbackUpdate(BaseModel):
    status: str = Field(..., pattern=r"^(pending|in_progress|resolved|rejected)$")
    admin_reply: str | None = Field(None, max_length=10000)


class FeedbackOut(BaseModel):
    id: int
    user_id: int | None
    username: str
    type: str
    title: str
    description: str
    expected_behavior: str | None
    actual_behavior: str | None
    steps_to_reproduce: str | None
    severity: str
    status: str
    admin_reply: str | None
    reviewed_by: int | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    comment_count: int = 0


class FeedbackCommentCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=5000)


class FeedbackCommentOut(BaseModel):
    id: int
    feedback_id: int
    user_id: int | None
    username: str
    content: str
    created_at: datetime


class FeedbackDetailOut(FeedbackOut):
    comments: list[FeedbackCommentOut] = Field(default_factory=list)
