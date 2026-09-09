from pydantic import BaseModel, Field
from typing import Any


class QuestionCreate(BaseModel):
    type: str = Field(..., pattern="^(single|multiple|judge|fill|essay)$")
    content: str
    options: list[Any] | None = None
    answer: str
    explanation: str | None = None
    tags: list[str] = Field(default_factory=list)
    bank_id: int | None = None


class QuestionOut(QuestionCreate):
    id: int

    model_config = {"from_attributes": True}


class ExamQuestionOut(QuestionOut):
    """A question as presented in an exam, with that exam's per-question score."""

    score: int = Field(..., ge=1)


class QuestionImport(BaseModel):
    file: bytes
