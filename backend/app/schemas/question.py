from pydantic import BaseModel, Field


class QuestionCreate(BaseModel):
    type: str = Field(..., pattern="^(single|multiple|judge|fill|essay)$")
    content: str
    options: list[str] | None = None
    answer: str
    explanation: str | None = None
    tags: list[str] = Field(default_factory=list)
    bank_id: int | None = None


class QuestionOut(QuestionCreate):
    id: int
    #: 解析来源标记（'ai' / 'human' / None）。只读：由写入路径维护，不接受客户端提交
    #: （因此加在 QuestionOut 而不是 QuestionCreate 上）。
    explanation_origin: str | None = None

    model_config = {"from_attributes": True}


class ExamQuestionOut(QuestionOut):
    """A question as presented in an exam, with that exam's per-question score."""

    score: int = Field(..., ge=1)


class QuestionImport(BaseModel):
    file: bytes
