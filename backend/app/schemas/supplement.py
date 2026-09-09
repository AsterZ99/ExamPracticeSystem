from pydantic import BaseModel, Field
from datetime import datetime


class SupplementCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=5000)


class SupplementOut(BaseModel):
    id: int
    question_id: int | None
    user_id: int | None
    username: str
    content: str
    status: str
    review_comment: str | None = None
    created_at: datetime | None = None
    reviewed_at: datetime | None = None

    model_config = {"from_attributes": True}


class SupplementReview(BaseModel):
    status: str = Field(..., pattern=r"^(approved|rejected)$")
    content: str | None = Field(None, max_length=5000)
    review_comment: str | None = Field(None, max_length=2000)
