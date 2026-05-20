from pydantic import BaseModel
from datetime import datetime
from typing import Any


class AttemptSubmit(BaseModel):
    answers: dict[str, Any]  # {question_id: answer}


class AttemptOut(BaseModel):
    id: int
    user_id: int
    exam_id: int
    score: int
    timestamp: datetime

    model_config = {"from_attributes": True}
