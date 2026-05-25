from pydantic import BaseModel, Field, model_validator
from datetime import datetime


class ExamSectionCreate(BaseModel):
    question_type: str = Field(..., pattern=r"^(single|multiple|judge|fill|essay)$")
    question_count: int = Field(..., ge=1)
    score_per_question: int = Field(..., ge=1)


class ExamCreate(BaseModel):
    name: str
    duration_minutes: int = Field(30, ge=1)
    sections: list[ExamSectionCreate] = Field(..., min_length=1)
    is_official: bool = False
    visibility: str = "private"
    bank_id: int | None = None

    @model_validator(mode="after")
    def resolve_visibility(self):
        if self.is_official:
            self.visibility = "official"
        return self


class VisibilityUpdate(BaseModel):
    visibility: str = Field(..., pattern=r"^(private|shared|official)$")


class ExamSectionOut(BaseModel):
    id: int
    exam_id: int
    question_type: str
    question_count: int
    score_per_question: int

    model_config = {"from_attributes": True}


class ExamOut(BaseModel):
    id: int
    name: str
    duration_minutes: int
    creator_id: int | None = None
    is_official: bool = False
    visibility: str = "private"
    bank_id: int | None = None
    create_time: datetime
    sections: list[ExamSectionOut] = Field(default_factory=list)

    model_config = {"from_attributes": True}
