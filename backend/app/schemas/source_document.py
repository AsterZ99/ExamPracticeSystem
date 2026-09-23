"""资料库与 AI 任务的响应模型（`AiMcpIntegration.md` §11.1）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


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
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    model_config = {"from_attributes": True}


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
    version: SourceDocumentVersionOut
    job: AiJobOut
    #: 抽取期发现但不致命的情况（例如扫描页），供前端提示。
    warnings: list[str] = Field(default_factory=list)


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
