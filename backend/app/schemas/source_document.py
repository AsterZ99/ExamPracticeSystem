"""资料库与 AI 任务的响应模型（`AiMcpIntegration.md` §11.1）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.models.ai_job import coerce_warnings


class SourceDocumentVersionOut(BaseModel):
    id: int
    document_id: int
    version_number: int
    original_filename: str
    sha256: str
    mime_type: str
    byte_size: int
    status: str
    extracted_char_count: int
    page_or_block_count: int
    error_code: str | None
    error_message: str | None
    created_at: datetime
    ready_at: datetime | None

    model_config = {"from_attributes": True}


class AiJobOut(BaseModel):
    id: int
    job_type: str
    target_id: int
    status: str
    total_units: int
    completed_units: int
    failed_units: int
    retry_count: int
    max_retries: int
    locked_by: str | None
    error_code: str | None
    error_message: str | None
    #: 任务体报告的非致命提示（Q53/AUD-AI-03）。NULL 与 `[]` 对外是同一件事：
    #: 历史行与不产生警告的任务体都是 NULL。
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    model_config = {"from_attributes": True}

    @field_validator("warnings", mode="before")
    @classmethod
    def _normalize_warnings(cls, value: Any) -> list[str]:
        return coerce_warnings(value)


class BankSourceVersionOut(BaseModel):
    bank_id: int
    source_version_id: int
    is_active: bool
    priority: int
    created_at: datetime

    model_config = {"from_attributes": True}


class SourceDocumentOut(BaseModel):
    id: int
    title: str
    description: str | None
    current_version_id: int | None
    created_by: int | None
    created_at: datetime
    updated_at: datetime
    current_version: SourceDocumentVersionOut | None = None
    version_count: int = 0
    latest_job: AiJobOut | None = None

    model_config = {"from_attributes": True}


class SourceDocumentDetail(SourceDocumentOut):
    versions: list[SourceDocumentVersionOut] = Field(default_factory=list)
    bindings: list[BankSourceVersionOut] = Field(default_factory=list)


class SourceDocumentUploadResult(BaseModel):
    document: SourceDocumentOut
    version: SourceDocumentVersionOut
    #: 命中内容寻址去重时为 True：文件没有重写、也没有新建版本（AC-AI-07）。
    reused: bool
    job: AiJobOut | None = None


class SourceVersionProcessResult(BaseModel):
    """`POST …/process` 与 `…/reindex` 的响应。

    这里**没有** `warnings`（Q53/AUD-AI-03）：warnings 是抽取期的产物，
    而这两个端点只做廉价探针、不抽正文。它们改从任务行读（`AiJobOut.warnings`）。
    `probed_page_or_block_count` 是探针**实际数到**的页/块数 ——
    不是抽取完成后的统计，所以字段名刻意不叫 `page_or_block_count`。
    """

    version: SourceDocumentVersionOut
    job: AiJobOut
    probed_page_or_block_count: int
    #: 该版本已有在途任务时为 True：本次请求**复用**了它而没有排第二条
    #: （Q60/RA-AI-02 —— 同一版本至多一条在途任务）。
    reused: bool = False


class SourceDocumentListOut(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[SourceDocumentOut]


class SourceChunkOut(BaseModel):
    id: int
    ordinal: int
    char_count: int
    content_hash: str
    locator: dict[str, Any]
    preview: str

    model_config = {"from_attributes": True}


class BankSourceVersionEntry(BaseModel):
    source_version_id: int
    is_active: bool = True
    priority: int = 0


class BankSourceVersionsUpdate(BaseModel):
    entries: list[BankSourceVersionEntry] = Field(default_factory=list)
