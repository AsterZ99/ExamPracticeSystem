from pydantic import BaseModel, Field
from datetime import datetime


class ExamCreate(BaseModel):
    name: str
    question_ids: list[int] = Field(..., min_length=1)


class ExamOut(BaseModel):
    id: int
    name: str
    question_ids: list[int]
    create_time: datetime

    model_config = {"from_attributes": True}
