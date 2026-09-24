"""资料管理 REST API（`AiMcpIntegration.md` §11.1 的 P1 子集）。

全部接口**仅管理员可用**，错误统一为 `{detail:{code,message,context}}`：
校验类错误复用 `upload_limits.upload_http_exception`（413/422 口径与题目导入一致），
存储类错误走 `source_storage.source_storage_http_exception`。

上传期与处理期的校验分工（AC-AI-05 的映射依赖这一点）：

| 失败类型 | 判定点 | 结果 |
|---|---|---|
| 超限（字节）、伪造 MIME、ZIP 炸弹、非受支持类型 | 上传 | 413 / 422，**不落任何行** |
| 损坏文件、PDF 页数超限 | 上传 + `POST …/process`（廉价结构探针） | 413 / 422，**不落任何行** |
| 无文本资料（扫描件等） | 抽取任务（worker） | 版本与任务均落 `SOURCE_TEXT_NOT_FOUND` |

**正文抽取一次也不在 HTTP 请求里做**（Q53/AUD-AI-03）。上传期与
`POST …/process` 都只跑"打开容器、数页/块"级别的**廉价**探针（代价与文件大小同阶），
最多 2000 页的文本解析留在带真实进度的任务里 —— 否则请求线程被占住，
后台又要把同一份文件再解析一遍。抽取期产生的 warnings 写在**任务行**上
（`ai_jobs.warnings`，Q53 的配套迁移 035），由 `GET /ai-jobs/{id}` 与资料详情读。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.features import require_ai_source_enabled
from app.core.security import require_admin
from app.models.ai_job import AiJob
from app.models.bank_source_version import BankSourceVersion
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.models.user import User
from app.schemas.source_document import (
    AiJobOut,
    BankSourceVersionOut,
    BankSourceVersionsUpdate,
    SourceChunkOut,
    SourceDocumentDetail,
    SourceDocumentListOut,
    SourceDocumentOut,
    SourceDocumentUploadResult,
    SourceDocumentVersionOut,
    SourceVersionProcessResult,
)
from app.services import source_documents as sources
from app.services.ai_jobs import AiJobConflictError, enqueue_exclusive
from app.services.source_extract import probe_source_structure
from app.services.source_storage import (
    SourceLimits,
    SourcePayload,
    SourceStorageError,
    prepare_source_payload,
    read_source_bytes,
    source_storage_http_exception,
)
from app.services.upload_limits import (
    UploadValidationError,
    read_limited,
    upload_http_exception,
)

# 整块接口挂在 `AI_SOURCE_ENABLED` 闸门后面（§14.2：应用回滚靠关开关完成）。
# 这里是 **router 级** dependencies，会并入每一条路由的依赖树，所以逐端点再写一遍是多余的。
router = APIRouter(
    tags=["source-documents"],
    dependencies=[Depends(require_ai_source_enabled)],
)

#: 预览摘要长度：够在前端列表里辨认这一块是什么，又不会把正文整段吐出去。
CHUNK_PREVIEW_CHARS = 120


def _error(status_code: int, code: str, message: str, context: dict | None = None) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message, "context": context or {}},
    )


def _read_upload(file: UploadFile) -> bytes:
    """读取上传字节并按上限截断；超限直接抛结构化 413。"""

    return read_limited(file.file, settings.UPLOAD_MAX_BYTES)


def _prepare_upload(file: UploadFile) -> tuple[bytes, SourcePayload]:
    """上传期全部校验：三重类型校验 + 压缩包炸弹防护 + 廉价结构探针。

    这一步在**写任何数据库行之前**完成，所以被拒的上传不会留下半个版本行。
    """

    limits = SourceLimits.from_settings()
    raw = _read_upload(file)
    payload = prepare_source_payload(file.filename, file.content_type, raw, limits=limits)
    probe_source_structure(raw, payload.extension, max_pages=limits.max_pages)
    return raw, payload


def _require_document(db: Session, document_id: int) -> SourceDocument:
    document = db.get(SourceDocument, document_id)
    if document is None:
        raise _error(status.HTTP_404_NOT_FOUND, "SOURCE_DOCUMENT_NOT_FOUND", "资料不存在")
    return document


def _require_version(db: Session, version_id: int) -> SourceDocumentVersion:
    version = db.get(SourceDocumentVersion, version_id)
    if version is None:
        raise _error(status.HTTP_404_NOT_FOUND, "SOURCE_VERSION_NOT_FOUND", "资料版本不存在")
    return version


def _latest_job(db: Session, version_id: int) -> AiJob | None:
    return (
        db.query(AiJob)
        .filter(AiJob.target_id == version_id)
        .order_by(AiJob.id.desc())
        .first()
    )


def _document_out(db: Session, document: SourceDocument) -> SourceDocumentOut:
    version = (
        db.get(SourceDocumentVersion, document.current_version_id)
        if document.current_version_id
        else None
    )
    version_count = (
        db.query(func.count(SourceDocumentVersion.id))
        .filter(SourceDocumentVersion.document_id == document.id)
        .scalar()
        or 0
    )
    job = _latest_job(db, version.id) if version is not None else None

    payload = SourceDocumentOut.model_validate(document)
    payload.current_version = (
        SourceDocumentVersionOut.model_validate(version) if version is not None else None
    )
    payload.version_count = int(version_count)
    payload.latest_job = AiJobOut.model_validate(job) if job is not None else None
    return payload


def _fallback_title(filename: str | None) -> str:
    stem = (filename or "").rsplit("/", 1)[-1].rsplit(".", 1)[0].strip()
    return (stem or "未命名资料")[:255]


def _queue_extract_if_needed(
    db: Session,
    version: SourceDocumentVersion,
    *,
    reused: bool,
    admin: User,
) -> AiJobOut | None:
    """确保该版本有一条抽取任务在途（Q60/RA-AI-02 的唯一入队口）。

    命中内容去重且已经处理好的版本不需要重跑；否则入队 —— `extract` 与
    `reindex` 同属一个冲突组（都重写 chunk），该版本组内已有在途任务时
    **复用它**（`enqueue_exclusive`），同一份工作不排两份，两个 worker
    也就不会同时写同一版本的 chunk 与状态。
    """

    if reused and version.status == "ready":
        return None
    job, _reused = enqueue_exclusive(
        db,
        job_type="extract",
        target_id=version.id,
        created_by=admin.id,
        lock=sources.lock_version_row,
    )
    return AiJobOut.model_validate(job)


def _ingest(
    db: Session,
    document: SourceDocument,
    file: UploadFile,
    raw: bytes,
    admin: User,
) -> SourceDocumentUploadResult:
    """落盘登记并排抽取任务。

    注意 `add_document_version` 会再次执行上传期校验（它是纯函数，代价只是一次
    SHA-256），这是刻意的：服务层不该假设调用方已经校验过。
    """

    try:
        ingest = sources.add_document_version(
            db,
            document,
            filename=file.filename,
            raw=raw,
            declared_content_type=file.content_type,
            created_by=admin.id,
        )
    except UploadValidationError as exc:
        raise upload_http_exception(exc) from exc
    except SourceStorageError as exc:
        raise source_storage_http_exception(exc) from exc

    version = ingest.version
    return SourceDocumentUploadResult(
        document=_document_out(db, document),
        version=SourceDocumentVersionOut.model_validate(version),
        reused=ingest.reused,
        job=_queue_extract_if_needed(db, version, reused=ingest.reused, admin=admin),
    )


@router.post(
    "/source-documents",
    response_model=SourceDocumentUploadResult,
    status_code=status.HTTP_201_CREATED,
)
def upload_source_document(
    file: UploadFile = File(...),
    title: str | None = Form(None, max_length=255),
    description: str | None = Form(None),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """上传一份新资料，返回 document / version / job（AC-AI-04）。"""

    try:
        raw, payload = _prepare_upload(file)
        # Q54/AUD-AI-04：内容已属于别的资料时，**在创建 document 之前**拒绝。
        # 反过来（先建 document 再查重）会留下一个没有 current version 的孤儿资料，
        # 而响应里返回的却是别人的版本 —— document/version 归属自相矛盾。
        # 这是尽力而为的快路径；真正的保证在 `create_document_with_version`
        # 的同事务 + 唯一约束上（Q61/RA-AI-03：并发新建也要零孤儿）。
        sources.assert_content_unowned(db, payload.sha256)
    except UploadValidationError as exc:
        raise upload_http_exception(exc) from exc

    try:
        # Q61/RA-AI-03：document 与首个 version 在**同一事务**里落库。
        # 唯一冲突整体回滚 —— 失败请求不留 `current_version_id = NULL` 的资料。
        document, ingest = sources.create_document_with_version(
            db,
            title=(title or "").strip() or _fallback_title(file.filename),
            filename=file.filename,
            raw=raw,
            declared_content_type=file.content_type,
            description=(description or "").strip() or None,
            created_by=admin.id,
        )
    except SourceStorageError as exc:
        raise source_storage_http_exception(exc) from exc
    except UploadValidationError as exc:
        # Q67/TA-AI-03：并发新建的竞争失败发生在前置查重**之后** —— 服务层
        # 抛的 `SOURCE_CONTENT_ALREADY_EXISTS` / `SOURCE_VERSION_CONFLICT`
        # 必须在这里转成结构化 422，否则输家拿到的是未审计的 500。
        # 数据库侧已由同事务保证零孤儿，这里补齐的是 HTTP 错误契约。
        raise upload_http_exception(exc) from exc

    version = ingest.version
    return SourceDocumentUploadResult(
        document=_document_out(db, document),
        version=SourceDocumentVersionOut.model_validate(version),
        reused=ingest.reused,
        job=_queue_extract_if_needed(db, version, reused=ingest.reused, admin=admin),
    )


@router.get("/source-documents", response_model=SourceDocumentListOut)
def list_source_documents(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    version_status: str | None = Query(None, description="按当前版本状态筛选"),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """分页列出资料，可按当前版本状态筛选（§11.1）。"""

    query = db.query(SourceDocument)
    if version_status:
        query = query.join(
            SourceDocumentVersion,
            SourceDocument.current_version_id == SourceDocumentVersion.id,
        ).filter(SourceDocumentVersion.status == version_status)
    total = int(query.count())
    rows = (
        query.order_by(SourceDocument.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return SourceDocumentListOut(
        total=total,
        page=page,
        page_size=page_size,
        items=[_document_out(db, row) for row in rows],
    )


@router.get("/source-documents/{document_id}", response_model=SourceDocumentDetail)
def get_source_document(
    document_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """资料详情：全部版本、题库绑定与当前版本的最新任务。"""

    document = _require_document(db, document_id)
    versions = (
        db.query(SourceDocumentVersion)
        .filter(SourceDocumentVersion.document_id == document.id)
        .order_by(SourceDocumentVersion.version_number.desc())
        .all()
    )
    version_ids = [version.id for version in versions]
    bindings = (
        db.query(BankSourceVersion)
        .filter(BankSourceVersion.source_version_id.in_(version_ids))
        .all()
        if version_ids
        else []
    )

    detail = SourceDocumentDetail(**_document_out(db, document).model_dump())
    detail.versions = [SourceDocumentVersionOut.model_validate(v) for v in versions]
    detail.bindings = [BankSourceVersionOut.model_validate(b) for b in bindings]
    return detail


@router.post(
    "/source-documents/{document_id}/versions",
    response_model=SourceDocumentUploadResult,
    status_code=status.HTTP_201_CREATED,
)
def upload_source_document_version(
    document_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """上传新版本；旧版本行与其历史引用保持不变（AC-AI-07）。"""

    document = _require_document(db, document_id)
    try:
        raw, _payload = _prepare_upload(file)
    except UploadValidationError as exc:
        raise upload_http_exception(exc) from exc
    return _ingest(db, document, file, raw, admin)


def _preflight_and_queue(
    db: Session,
    version: SourceDocumentVersion,
    admin: User,
    *,
    job_type: str,
) -> SourceVersionProcessResult:
    """**廉价**预检通过后，把抽取任务排进队列（Q53/AUD-AI-03）。

    这里刻意只做 `probe_source_structure`：打开容器 + 数页/块，代价与文件大小同阶，
    足以立刻给出 413/422（拼坏、页数超限）。**不**做正文抽取 ——
    那是最多 2000 页的解析，塞进请求线程会把一次 API 调用变成分钟级阻塞，
    而 worker 紧接着还要再解析同一份文件（重复计算）。
    「无文本资料」同样由 worker 判定：它必须落成版本与任务上的
    `SOURCE_TEXT_NOT_FOUND`，而不是一个只在这一刻存在过的 422。
    """

    try:
        raw = read_source_bytes(version.storage_key, root=settings.SOURCE_STORAGE_ROOT)
        extension = version.storage_key.rsplit(".", 1)[-1]
        page_or_block_count = probe_source_structure(
            raw, extension, max_pages=settings.SOURCE_MAX_PAGES
        )
    except UploadValidationError as exc:
        raise upload_http_exception(exc) from exc
    except SourceStorageError as exc:
        raise source_storage_http_exception(exc) from exc

    try:
        job, reused = enqueue_exclusive(
            db,
            job_type=job_type,
            target_id=version.id,
            created_by=admin.id,
            # 入队决策与检查在同一个对版本行持锁的事务里（Q60/RA-AI-02）：
            # 两名管理员连点 process/reindex，后到者会复用先到者的任务，
            # 而不是排出第二条、让两个 worker 同时写同一版本。
            lock=sources.lock_version_row,
        )
    except AiJobConflictError as exc:
        # Q66/TA-AI-02：在途任务是**另一件事**（如 index 在跑时触发 reindex），
        # 复用会张冠李戴，只能显式拒绝 —— 给管理员一个可操作的 409，
        # 而不是让两个 worker 交错改写同一版本的 chunk / 向量 / 状态。
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "AI_JOB_CONFLICT",
                "message": str(exc),
                "context": {
                    "requested_job_type": exc.job_type,
                    "conflicting_job_id": exc.conflicting.id,
                    "conflicting_job_type": exc.conflicting.job_type,
                },
            },
        ) from exc
    return SourceVersionProcessResult(
        version=SourceDocumentVersionOut.model_validate(version),
        job=AiJobOut.model_validate(job),
        probed_page_or_block_count=page_or_block_count,
        reused=reused,
    )


@router.post(
    "/source-document-versions/{version_id}/process",
    response_model=SourceVersionProcessResult,
)
def process_source_version(
    version_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """启动抽取与分块。预检失败直接返回结构化 413/422，不进队列。"""

    version = _require_version(db, version_id)
    return _preflight_and_queue(db, version, admin, job_type="extract")


@router.post(
    "/source-document-versions/{version_id}/reindex",
    response_model=SourceVersionProcessResult,
)
def reindex_source_version(
    version_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """重建该版本的抽取产物。

    P1 还没有向量，所以"重建"就是重跑抽取与分块；P2 接入 embedding 后，
    这里会扩展成"按 active profile 重建向量"（§5.5）。
    """

    version = _require_version(db, version_id)
    return _preflight_and_queue(db, version, admin, job_type="reindex")


@router.get(
    "/source-document-versions/{version_id}/chunks", response_model=list[SourceChunkOut]
)
def list_source_chunks(
    version_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """读取某个版本的文本块，用于核对 locator 能回溯到原件（AC-AI-06）。"""

    _require_version(db, version_id)
    rows = (
        db.query(SourceChunk)
        .filter(SourceChunk.source_version_id == version_id)
        .order_by(SourceChunk.ordinal)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [
        SourceChunkOut(
            id=row.id,
            ordinal=row.ordinal,
            char_count=row.char_count,
            content_hash=row.content_hash,
            locator=row.locator,
            preview=row.content[:CHUNK_PREVIEW_CHARS],
        )
        for row in rows
    ]


@router.get("/ai-jobs/{job_id}", response_model=AiJobOut)
def get_ai_job(
    job_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """读取任务真实进度（§5.6：前端不做假增长）。"""

    job = db.get(AiJob, job_id)
    if job is None:
        raise _error(status.HTTP_404_NOT_FOUND, "AI_JOB_NOT_FOUND", "任务不存在")
    return AiJobOut.model_validate(job)


@router.get("/banks/{bank_id}/source-versions", response_model=list[BankSourceVersionOut])
def list_bank_source_versions(
    bank_id: int,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """读取题库当前的资料绑定。

    必须有这个读接口：`PUT` 是**整体替换**语义，前端要改一个绑定就得先知道
    其余绑定是什么，否则一次写入会顺手把别的资料解绑（§5.3）。
    """

    if db.get(QuestionBank, bank_id) is None:
        raise _error(status.HTTP_404_NOT_FOUND, "BANK_NOT_FOUND", "题库不存在")

    rows = (
        db.query(BankSourceVersion)
        .filter(BankSourceVersion.bank_id == bank_id)
        .order_by(BankSourceVersion.priority, BankSourceVersion.source_version_id)
        .all()
    )
    return [BankSourceVersionOut.model_validate(row) for row in rows]


@router.put("/banks/{bank_id}/source-versions", response_model=list[BankSourceVersionOut])
def update_bank_source_versions(
    bank_id: int,
    body: BankSourceVersionsUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """整体替换题库的资料绑定（§5.3）。提交的是最终状态，不是增量。"""

    if db.get(QuestionBank, bank_id) is None:
        raise _error(status.HTTP_404_NOT_FOUND, "BANK_NOT_FOUND", "题库不存在")

    entries = [
        (entry.source_version_id, entry.is_active, entry.priority) for entry in body.entries
    ]
    version_ids = [source_version_id for source_version_id, _, _ in entries]
    if version_ids:
        found = {
            row.id
            for row in db.query(SourceDocumentVersion.id)
            .filter(SourceDocumentVersion.id.in_(version_ids))
            .all()
        }
        missing = sorted(set(version_ids) - found)
        if missing:
            raise _error(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "SOURCE_VERSION_NOT_FOUND",
                "绑定的资料版本不存在",
                {"source_version_ids": missing},
            )

    rows = sources.bind_bank_sources(
        db, bank_id=bank_id, entries=entries, created_by=admin.id
    )
    return [BankSourceVersionOut.model_validate(row) for row in rows]
