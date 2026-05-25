from pydantic import BaseModel, Field
from typing import Any


class QuestionCreate(BaseModel):
    type: str = Field(..., pattern="^(single|multiple|judge|fill|essay)$")
    content: str
    options: list[Any] | None = None
    answer: str
    explanation: str | None = None
    score: int = 1
    tags: list[str] = Field(default_factory=list)
    difficulty: int = 1
    bank_id: int | None = None


class QuestionOut(QuestionCreate):
    id: int

    model_config = {"from_attributes": True}


class QuestionImport(BaseModel):
    file: bytes
