"""资料库领域逻辑与抽取任务体（`AiMcpIntegration.md` §5.1～5.4、§6；AC-AI-04～08）。

这里把「存储校验（`source_storage`）」「抽取分块（`source_extract`）」「队列语义
（`ai_jobs`）」三块拼成一条可用的业务链，并且只做这一件事。

关于 AC-AI-07 的一处**实现口径**（规格里的两条约束联立后的唯一解）：

- §5.2 要求 `storage_key` **唯一**，且「同一文件哈希重复上传时返回已有版本信息，
  不重复保存文件和向量」；
- 两者联立意味着"一份内容只对应一个版本行"。因此重复上传同一份文件**不会**
  产生新的 `version_number`，而是把既有版本行原样返回（`reused=True`），
  由调用方决定怎么展示。上传**不同**文件才会新增版本，旧版本行及其历史引用保持不变。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time import now_utc
from app.models.bank_source_version import BankSourceVersion
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.services.ai_jobs import JobOutcome
from app.services.source_extract import chunk_blocks, extract_source
from app.services.source_storage import (
    SourceLimits,
    SourcePayload,
    persist_source_payload,
    prepare_source_payload,
    read_source_bytes,
)
from app.services.upload_limits import UploadValidationError

#: 失败摘要入库前的截断长度（只存错误说明，绝不存原文正文）。
MAX_ERROR_MESSAGE_CHARS = 500


@dataclass(frozen=True)
class VersionIngest:
    """一次上传的结果。`reused=True` 表示命中了内容寻址去重，没有新建版本。"""

    version: SourceDocumentVersion
    reused: bool


def find_version_by_sha256(db: Session, sha256_hex: str) -> SourceDocumentVersion | None:
    """按内容哈希查已存在的版本 —— AC-AI-07「同哈希不重复保存」的入口。"""

    return (
        db.query(SourceDocumentVersion)
        .filter(SourceDocumentVersion.sha256 == sha256_hex)
        .order_by(SourceDocumentVersion.id)
        .first()
    )


def next_version_number(db: Session, document_id: int) -> int:
    current = (
        db.query(func.max(SourceDocumentVersion.version_number))
        .filter(SourceDocumentVersion.document_id == document_id)
        .scalar()
    )
    return (current or 0) + 1


def create_document(
    db: Session,
    *,
    title: str,
    description: str | None = None,
    created_by: int | None = None,
) -> SourceDocument:
    document = SourceDocument(title=title, description=description, created_by=created_by)
    db.add(document)
    db.commit()
    db.refresh(document)
    return document


def add_document_version(
    db: Session,
    document: SourceDocument,
    *,
    filename: str | None,
    raw: bytes,
    declared_content_type: str | None,
    created_by: int | None = None,
    storage_root: str | None = None,
    limits: SourceLimits | None = None,
) -> VersionIngest:
    """校验、落盘并登记一个新版本；内容已存在时直接复用既有版本行。"""

    effective_limits = limits or SourceLimits.from_settings()
    payload: SourcePayload = prepare_source_payload(
        filename, declared_content_type, raw, limits=effective_limits
    )

    existing = find_version_by_sha256(db, payload.sha256)
    if existing is not None:
        # 内容一模一样：文件不重写、向量不重算，直接把已有版本还回去。
        return VersionIngest(version=existing, reused=True)

    root = storage_root or settings.SOURCE_STORAGE_ROOT
    persist_source_payload(payload, root=root)

    version = SourceDocumentVersion(
        document_id=document.id,
        version_number=next_version_number(db, document.id),
        original_filename=(filename or payload.storage_key)[:255],
        storage_key=payload.storage_key,
        sha256=payload.sha256,
        mime_type=payload.mime_type,
        byte_size=payload.byte_size,
        status="uploaded",
        created_by=created_by,
    )
    db.add(version)
    db.flush()
    # 新上传的版本自动成为当前版本；旧版本行保持不动（不覆盖、可回溯）。
    document.current_version_id = version.id
    db.commit()
    db.refresh(version)
    return VersionIngest(version=version, reused=False)


def store_chunks(
    db: Session, version: SourceDocumentVersion, chunks: list
) -> tuple[int, int]:
    """把分块结果写入该版本，返回 (写入/更新条数, 删除条数)。

    **内容哈希相同的 chunk 保留原行**（因而保留 chunk ID）：
    §6.3 要求"只对文本哈希变化的 chunk 重新生成向量"，而 P4 之后的引用是挂在
    chunk ID 上的，所以重跑抽取必须尽量少动行。
    """

    existing = {
        row.ordinal: row
        for row in db.query(SourceChunk)
        .filter(SourceChunk.source_version_id == version.id)
        .all()
    }
    incoming: set[int] = set()
    changed = 0

    for chunk in chunks:
        incoming.add(chunk.ordinal)
        row = existing.get(chunk.ordinal)
        if row is None:
            db.add(
                SourceChunk(
                    source_version_id=version.id,
                    ordinal=chunk.ordinal,
                    content=chunk.content,
                    content_hash=chunk.content_hash,
                    locator=chunk.locator,
                    char_count=chunk.char_count,
                )
            )
            changed += 1
            continue
        if row.content_hash != chunk.content_hash:
            row.content = chunk.content
            row.content_hash = chunk.content_hash
            row.locator = chunk.locator
            row.char_count = chunk.char_count
            changed += 1
        elif row.locator != chunk.locator:
            # 文本没变、定位变了（例如抽取器升级）：只补定位，不动内容与 ID。
            row.locator = chunk.locator
            changed += 1

    removed = 0
    for ordinal, row in existing.items():
        if ordinal not in incoming:
            db.delete(row)
            removed += 1

    db.commit()
    return changed, removed


def process_extract(db: Session, job) -> JobOutcome:
    """`extract` 任务体：读原件 → 抽取 → 分块 → 落库 → 更新版本状态。"""

    version = db.get(SourceDocumentVersion, job.target_id)
    if version is None:
        raise UploadValidationError(
            "SOURCE_VERSION_NOT_FOUND",
            "任务指向的资料版本不存在",
            context={"version_id": job.target_id},
        )

    version.status = "extracting"
    version.error_code = None
    version.error_message = None
    db.commit()

    try:
        raw = read_source_bytes(version.storage_key, root=settings.SOURCE_STORAGE_ROOT)
        # 扩展名以存储键为准（服务端生成），不重新相信原始文件名。
        extension = version.storage_key.rsplit(".", 1)[-1]
        result = extract_source(
            raw, extension, max_pages=settings.SOURCE_MAX_PAGES
        )
        chunks = chunk_blocks(result.blocks, extension=extension)
    except UploadValidationError as exc:
        db.rollback()
        failed = db.get(SourceDocumentVersion, job.target_id)
        failed.status = "failed"
        failed.error_code = exc.code
        failed.error_message = str(exc)[:MAX_ERROR_MESSAGE_CHARS]
        db.commit()
        raise

    store_chunks(db, version, chunks)

    version.status = "ready"
    version.extracted_char_count = result.char_count
    version.page_or_block_count = result.page_or_block_count
    version.ready_at = now_utc()
    version.error_code = None
    version.error_message = None
    db.commit()

    return JobOutcome(
        total_units=len(chunks),
        completed_units=len(chunks),
        failed_units=0,
        warnings=list(result.warnings),
    )


def bind_bank_sources(
    db: Session,
    *,
    bank_id: int,
    entries: list[tuple[int, bool, int]],
    created_by: int | None = None,
) -> list[BankSourceVersion]:
    """整体替换某个题库的资料绑定。

    `entries` 是 `(source_version_id, is_active, priority)` 列表；
    未出现在列表里的旧绑定会被删除（前端提交的是"最终状态"而不是增量）。
    """

    rows = {
        row.source_version_id: row
        for row in db.query(BankSourceVersion)
        .filter(BankSourceVersion.bank_id == bank_id)
        .all()
    }
    keep: set[int] = set()
    for source_version_id, is_active, priority in entries:
        keep.add(source_version_id)
        row = rows.get(source_version_id)
        if row is None:
            db.add(
                BankSourceVersion(
                    bank_id=bank_id,
                    source_version_id=source_version_id,
                    is_active=is_active,
                    priority=priority,
                    created_by=created_by,
                )
            )
        else:
            row.is_active = is_active
            row.priority = priority

    for source_version_id, row in rows.items():
        if source_version_id not in keep:
            db.delete(row)

    db.commit()
    return (
        db.query(BankSourceVersion)
        .filter(BankSourceVersion.bank_id == bank_id)
        .order_by(BankSourceVersion.priority, BankSourceVersion.source_version_id)
        .all()
    )
