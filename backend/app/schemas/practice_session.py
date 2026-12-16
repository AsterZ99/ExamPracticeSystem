from datetime import datetime
from pydantic import BaseModel, Field, model_validator


class PracticeSessionCreate(BaseModel):
    mode: str = Field("practice", pattern="^(practice|browse)$")
    types: list[str] | str = Field(default_factory=list)
    order: str = Field("sequential", pattern="^(sequential|random)$")
    limit: int = Field(50, ge=1, le=10000)
    bank_id: int | None = None
    single_answer: list[str] | str | None = None
    exclude_all_correct_multi: bool = False
    judge_answer: str | None = None
    shuffle_options: bool = False

    @model_validator(mode="after")
    def normalize_types(self):
        if isinstance(self.types, str):
            self.types = [item.strip() for item in self.types.split(",") if item.strip()]
        else:
            self.types = [str(item).strip() for item in self.types if str(item).strip()]
        if isinstance(self.single_answer, str):
            self.single_answer = [item.strip().upper() for item in self.single_answer.split(",") if item.strip()]
        elif self.single_answer is not None:
            self.single_answer = [str(item).strip().upper() for item in self.single_answer if str(item).strip()]
        return self


class PracticeSessionSummary(BaseModel):
    practice_session_id: int
    mode: str
    total: int
    page_size: int
    total_pages: int
    question_ids: list[int]
    question_types: list[str]
    answered_question_ids: list[int] = Field(default_factory=list)
    correct_question_ids: list[int] = Field(default_factory=list)
    expires_at: datetime
    status: str


class PracticeSessionItem(BaseModel):
    index: int
    id: int
    type: str
    content: str
    options: list[str] | None = None
    # Answers are deliberately nullable: free practice receives them only
    # after POST /answers, while browse mode may display them immediately.
    answer: str | None = None
    explanation: str | None = None
    #: 解析来源标记（'ai' / 'human' / None）。与 `explanation` 同进同出：
    #: 练习模式未作答时不返回解析，也就没有来源可言。
    explanation_origin: str | None = None
    tags: list[str] = Field(default_factory=list)
    bank_id: int | None = None
    user_answer: str | list[str] | None = None
    correct: bool | None = None


class PracticeSessionItems(BaseModel):
    practice_session_id: int
    offset: int
    limit: int
    total: int
    items: list[PracticeSessionItem]


class PracticeAnswerCreate(BaseModel):
    question_id: int
    user_answer: str | list[str]
    event_id: str | None = Field(None, min_length=1, max_length=128)


class PracticeAnswerResult(BaseModel):
    practice_session_id: int
    question_id: int
    correct: bool
    answer: str
    explanation: str | None = None
    #: 解析来源标记（'ai' / 'human' / None）——练习反馈展示实时题目的解析。
    explanation_origin: str | None = None
    user_answer: str | list[str]
