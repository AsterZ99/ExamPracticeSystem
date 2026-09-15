from pydantic import BaseModel, Field
from datetime import datetime
from typing import Any
from app.schemas.question import ExamQuestionOut


class ExamSectionCreate(BaseModel):
    question_type: str = Field(..., pattern=r"^(single|multiple|judge|fill|essay)$")
    # Manual composition supplies the count.  Automatic composition supplies
    # only the score and the server calculates/stores the count.
    question_count: int | None = Field(None, ge=1)
    score_per_question: int = Field(..., ge=1, le=100)


class ExamCreate(BaseModel):
    name: str
    duration_minutes: int = Field(30, ge=1)
    sections: list[ExamSectionCreate] = Field(..., min_length=1)
    visibility: str = "private"
    bank_id: int | None = None
    shuffle_options: bool = False
    auto_compose: bool = False
    # Automatic papers are created from a short-lived server preview.  The
    # field remains optional at schema level so manual papers and legacy
    # clients receive a clear business error instead of a 422 validation
    # failure when they omit it.
    composition_token: str | None = Field(None, max_length=4096)


class ExamUpdate(BaseModel):
    name: str | None = None
    duration_minutes: int | None = Field(None, ge=1)
    # A section update replaces the complete composition configuration.  The
    # API deliberately does not accept a partial section list: total score,
    # duplicate types and bank capacity must be validated as one unit.
    sections: list[ExamSectionCreate] | None = Field(None, min_length=1)
    auto_compose: bool | None = None
    shuffle_options: bool | None = None
    composition_token: str | None = Field(None, max_length=4096)


class ExamComposePreviewRequest(BaseModel):
    bank_id: int | None = None
    sections: list[ExamSectionCreate] = Field(..., min_length=1)


class ExamComposePreviewSection(BaseModel):
    question_type: str
    question_count: int = Field(..., ge=1)
    score_per_question: int = Field(..., ge=1)
    subtotal_score: int = Field(..., ge=1)
    available_count: int = Field(..., ge=0)


class ExamComposePreviewOut(BaseModel):
    resolved_sections: list[ExamComposePreviewSection]
    subtotal_score: int
    total_questions: int
    available_counts: dict[str, int]
    candidate_count: int
    randomized: bool
    warnings: list[str] = Field(default_factory=list)
    composition_token: str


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
    creator_name: str | None = None
    visibility: str = "private"
    shuffle_options: bool = False
    auto_compose: bool = False
    bank_id: int | None = None
    create_time: datetime
    sections: list[ExamSectionOut] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class ExamSessionOut(BaseModel):
    session_id: int
    exam_id: int
    started_at: datetime
    expires_at: datetime
    questions: list[ExamQuestionOut]
    reused: bool = False
    status: str = "active"
    revision: int = 0
    draft_answers: dict[str, Any] = Field(default_factory=dict)
    marked_question_ids: list[int] = Field(default_factory=list)


class ExamSessionDraft(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)
    marked_question_ids: list[int] = Field(default_factory=list)
    # Clients must echo the revision returned by /start or the previous save.
    # Omitting it is a request-contract error rather than an implicit merge.
    expected_revision: int = Field(..., ge=0)
    client_updated_at: datetime | None = None


class ExamSessionDraftOut(BaseModel):
    session_id: int
    exam_id: int
    status: str
    revision: int
    draft_answers: dict[str, Any] = Field(default_factory=dict)
    marked_question_ids: list[int] = Field(default_factory=list)
    draft_updated_at: datetime | None = None
