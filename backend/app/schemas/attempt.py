from pydantic import BaseModel, Field
from datetime import datetime
from typing import Any


class AttemptSubmit(BaseModel):
    answers: dict[str, Any]
    question_ids: list[int] = Field(default_factory=list)
    session_id: int | None = None


class AttemptOut(BaseModel):
    id: int
    user_id: int | None
    exam_id: int | None
    score: int
    timestamp: datetime

    model_config = {"from_attributes": True}


class QuestionResult(BaseModel):
    question_id: int
    correct: bool
    user_answer: str
    correct_answer: str
    score: int
    max_score: int
    explanation: str | None = None


class AttemptResult(BaseModel):
    attempt_id: int
    score: int
    total: int
    details: list[QuestionResult]


class QuestionDetail(BaseModel):
    question_id: int
    content: str
    type: str
    options: list[str] | None = None
    score: int
    max_score: int
    user_answer: str
    correct_answer: str
    correct: bool
    explanation: str | None = None


class AttemptDetailOut(BaseModel):
    attempt_id: int
    exam_id: int | None
    exam_name: str
    user_id: int | None
    score: int
    total: int
    timestamp: datetime
    details: list[QuestionDetail]
