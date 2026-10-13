"""资料库领域逻辑与抽取任务体（`AiMcpIntegration.md` §5.1～5.4、§6；AC-AI-04～08）。

这里把「存储校验（`source_storage`）」「抽取分块（`source_extract`）」「队列语义
（`ai_jobs`）」三块拼成一条可用的业务链，并且只做这一件事。

关于 AC-AI-07 的一处**实现口径**（规格里的两条约束联立后的唯一解）：

- §5.2 要求 `storage_key` **唯一**，且「同一文件哈希重复上传时返回已有版本信息，
  不重复保存文件和向量」；
- 两者联立意味着"一份内容只对应一个版本行"。因此重复上传同一份文件**不会**
  产生新的 `version_number`，而是把既有版本行原样返回（`reused=True`），
  由调用方决定怎么展示。上传**不同**文件才会新增版本，旧版本行及其历史引用保持不变。

**去重的边界是「一份逻辑资料」而不是「整个库」**（Q54/AUD-AI-04）。库里
`uq_source_document_versions_storage_key` 与 `document_id` 联立已经把
"一份内容 ↔ 一个版本行 ↔ 一份资料"钉死了，所以跨资料复用同一份原件在数据模型上
根本没有落脚点。旧实现按**全库**查哈希再复用，于是"上传到新资料"会返回一个
没有 current version 的新资料 + 别的资料的版本行 —— 归属自相矛盾，还会留下孤儿资料。
现在的处理是：同一资料内 → 复用；跨资料 → 结构化拒绝，并告出它已经属于谁。
真正要跨资料共享原件，需要独立抽象共享 blob 记录（每份逻辑资料仍各有自己的版本行），
那是数据模型变更，不在本次修复范围内。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time import now_utc
from app.models.bank_source_version import BankSourceVersion
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.services.ai_jobs import JobOutcome, assert_leased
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
    """按内容哈希查已存在的版本 —— AC-AI-07「同哈希不重复保存」的入口。

    **这是全库查询**：它的用途是回答"这份内容属于谁"（Q54 的归属判定与
    唯一冲突后的归因），不是"能不能复用"。能不能复用由
    `add_document_version` 按 `document_id` 判断。
    """

    return (
        db.query(SourceDocumentVersion)
        .filter(SourceDocumentVersion.sha256 == sha256_hex)
        .order_by(SourceDocumentVersion.id)
        .first()
    )


def content_already_exists_error(
    existing: SourceDocumentVersion, *, requested_document_id: int | None
) -> UploadValidationError:
    """内容已属于某份逻辑资料时的结构化错误（Q54/AUD-AI-04）。

    把"它已经属于谁"一并告诉调用方 —— 否则管理员只会看到"上传失败"，
    然后反复重试同一份文件。
    """

    return UploadValidationError(
        "SOURCE_CONTENT_ALREADY_EXISTS",
        "这份文件的内容已经属于另一份资料；同一份内容在库里只能有一个资料版本",
        context={
            "sha256": existing.sha256,
            "existing_document_id": int(existing.document_id),
            "existing_version_id": int(existing.id),
            "requested_document_id": requested_document_id,
        },
    )


def assert_content_unowned(db: Session, sha256_hex: str) -> None:
    """新建**资料**前的归属检查：这份内容不能已经属于任何资料（Q54）。

    必须在上传接口创建 `SourceDocument` **之前**调用：先建后查会留下一个
    没有 current version 的孤儿资料行。
    """

    existing = find_version_by_sha256(db, sha256_hex)
    if existing is not None:
        raise content_already_exists_error(existing, requested_document_id=None)


def next_version_number(db: Session, document_id: int) -> int:
    current = (
        db.query(func.max(SourceDocumentVersion.version_number))
        .filter(SourceDocumentVersion.document_id == document_id)
        .scalar()
    )
    return (current or 0) + 1


def _lock_row(db: Session, model: type, row_id: int) -> None:
    """对单行 `SELECT … FOR UPDATE`；非 PostgreSQL 方言没有行锁语义，直接跳过。"""

    if db.get_bind().dialect.name != "postgresql":
        return
    db.execute(select(model.id).where(model.id == row_id).with_for_update())


def lock_document_row(db: Session, document_id: int) -> None:
    """锁住 document 行，串行化同一份资料的版本号分配（Q58/AUD-AI-08）。

    为什么锁 document 而不是用全局序列：版本号是**按资料**从 1 开始的小整数
    （前端展示成 `v1`/`v2`），不是全局唯一标识。`SELECT … FOR UPDATE` 让第二个
    上传等第一个提交之后再读 `MAX(version_number)`，于是自然拿到 +1，而不是
    两个事务读到同一个最大值、靠唯一约束把后到的那个打成 500。

    必须在**取号之前**拿锁。SQLite 车道没有行锁语义（`FOR UPDATE` 被忽略），
    那里由 SQLite 自身的单写者串行化兜住。
    """

    _lock_row(db, SourceDocument, document_id)


def lock_version_row(db: Session, version_id: int) -> None:
    """锁住版本行，串行化同一版本的入队决策（Q60/RA-AI-02）。

    「查在途任务 → 插新任务」这两步必须发生在同一个对版本行持锁的事务里，
    否则两名管理员连点 process/reindex 会各自查到"没有在途任务"、各自插一条
    —— 两个 worker 随后会同时写同一版本的 chunk 与状态。行锁让后到者等到
    先到者提交，那时它就能查到那条在途任务并复用。SQLite 车道由单写者兜底。
    """

    _lock_row(db, SourceDocumentVersion, version_id)


def _translate_integrity_error(
    db: Session, *, sha256_hex: str, document_id: int
) -> UploadValidationError:
    """把登记的数据库唯一冲突翻译成带码的结构化错误，而不是让 500 冒到接口层。

    两台并发上传同一份内容时，后提交的那个会撞 `uq_..._storage_key`；
    此时文件已经落盘（内容寻址、幂等），而**赢家正引用着同一个文件** ——
    所以这里**不做删除**。在没有并发的情况下，跨资料重复内容已在
    `add_document_version` 里被提前拒绝，落不到这条路径上。
    """

    owner = find_version_by_sha256(db, sha256_hex)
    if owner is not None:
        return content_already_exists_error(owner, requested_document_id=document_id)
    return UploadValidationError(
        "SOURCE_VERSION_CONFLICT",
        "登记资料版本时发生并发冲突，请重试",
        context={"document_id": document_id},
    )


def create_document(
    db: Session,
    *,
    title: str,
    description: str | None = None,
    created_by: int | None = None,
) -> SourceDocument:
    """单独创建一份资料（不登记版本）。

    ⚠️ 新建**上传**不要用这个函数 —— 它先提交 document，版本登记若随后失败
    会留下没有 current version 的孤儿资料（Q61/RA-AI-03）。上传走
    `create_document_with_version()`。
    """

    document = SourceDocument(title=title, description=description, created_by=created_by)
    db.add(document)
    db.commit()
    db.refresh(document)
    return document


def create_document_with_version(
    db: Session,
    *,
    title: str,
    filename: str | None,
    raw: bytes,
    declared_content_type: str | None,
    description: str | None = None,
    created_by: int | None = None,
    storage_root: str | None = None,
    limits: SourceLimits | None = None,
) -> tuple[SourceDocument, VersionIngest]:
    """新建资料并登记首个版本，**两者同一事务**（Q61/RA-AI-03）。

    为什么必须同事务：旧流程 `create_document()`（提交）→ `add_document_version()`
    （再提交）之间隔着两次提交。两个并发新建用同一份内容时，双方都能在查重时
    看到"未归属"，后提交版本的一方撞 `uq_..._storage_key` —— 它的版本行回滚了，
    **document 却已经提交**，库里多出一个没有 current version 的孤儿资料，正是
    Q54 要消灭的残留。同事务之后，唯一冲突的回滚把 document 一起带走：
    并发新建的最终状态是「一个赢家，输家什么都没留下」。

    即便没有并发，原件落盘（`persist_source_payload`）之后、版本提交之前的
    任何失败，也不再留下半个资料行。落盘的文件本身是内容寻址、幂等的，
    回滚后留在盘上无害（赢家引用的正是同一个文件）。
    """

    document = SourceDocument(title=title, description=description, created_by=created_by)
    db.add(document)
    db.flush()  # 拿到 document.id；事务尚未提交

    try:
        ingest = add_document_version(
            db,
            document,
            filename=filename,
            raw=raw,
            declared_content_type=declared_content_type,
            created_by=created_by,
            storage_root=storage_root,
            limits=limits,
            commit=False,
        )
    except IntegrityError:
        # 整体回滚：document 与 version 一起消失，库里不留孤儿。
        db.rollback()
        # 只在错误路径重算一次 payload（纯 CPU 哈希），用于指认内容现在的归属。
        effective_limits = limits or SourceLimits.from_settings()
        payload = prepare_source_payload(
            filename, declared_content_type, raw, limits=effective_limits
        )
        owner = find_version_by_sha256(db, payload.sha256)
        if owner is not None:
            raise content_already_exists_error(owner, requested_document_id=None)
        raise UploadValidationError(
            "SOURCE_VERSION_CONFLICT",
            "登记资料版本时发生并发冲突，请重试",
            context={"title": title},
        )
    db.commit()
    db.refresh(document)
    db.refresh(ingest.version)
    return document, ingest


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
    commit: bool = True,
) -> VersionIngest:
    """校验、落盘并登记一个新版本；内容已存在时直接复用既有版本行。

    `commit=False` 把提交时机交给调用方（`create_document_with_version` 用它把
    document 与 version 并进同一事务）；此模式下唯一冲突**原样抛出**
    `IntegrityError`，由调用方决定回滚范围与对外错误。
    """

    effective_limits = limits or SourceLimits.from_settings()
    payload: SourcePayload = prepare_source_payload(
        filename, declared_content_type, raw, limits=effective_limits
    )

    existing = find_version_by_sha256(db, payload.sha256)
    if existing is not None:
        if existing.document_id != document.id:
            # 跨资料同内容：不用、也不借别人的版本行（Q54/AUD-AI-04）。
            raise content_already_exists_error(
                existing, requested_document_id=document.id
            )
        # 内容一模一样：文件不重写、向量不重算，直接把已有版本还回去。
        return VersionIngest(version=existing, reused=True)

    root = storage_root or settings.SOURCE_STORAGE_ROOT
    persist_source_payload(payload, root=root)

    # 取号前先锁 document 行（Q58/AUD-AI-08），否则并发上传会读到同一个 MAX。
    lock_document_row(db, document.id)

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
    try:
        db.add(version)
        db.flush()
        # 新上传的版本自动成为当前版本；旧版本行保持不动（不覆盖、可回溯）。
        document.current_version_id = version.id
        if commit:
            db.commit()
    except IntegrityError as exc:
        db.rollback()
        if not commit:
            raise
        raise _translate_integrity_error(
            db, sha256_hex=payload.sha256, document_id=document.id
        ) from exc
    if commit:
        db.refresh(version)
    return VersionIngest(version=version, reused=False)


def store_chunks(
    db: Session, version: SourceDocumentVersion, chunks: list
) -> tuple[int, int]:
    """把分块结果写入该版本，返回 (写入/更新条数, 删除条数)。

    **更新判定以落库正文的逐字比较为准**（Q122，第二十五轮审计）：正文哪怕
    只差一个全/半角也必须重写，否则"重抽取同版本"会留下旧正文、引用时效
    快照也会被误判为新鲜。`content_hash` 一律取 `chunk.content_hash`（逐字
    SHA-256），正文不变时**不写任何列**——含哈希口径升级的行也不回填：
    回填会把"旧候选提交时的快照"改写成当前证据，破坏"正文没变 ⟺ 哈希相等"
    的不变量（旧候选要引用新正文，走驳回重提流程）。

    **正文相同的 chunk 保留原行**（因而保留 chunk ID）：§6.3 要求"只对文本
    哈希变化的 chunk 重新生成向量"，而 P4 之后的引用是挂在 chunk ID 上的，
    所以重跑抽取必须尽量少动行。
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
        if row.content != chunk.content:
            # 逐字正文变了：正文、哈希、定位、字数一起换新；ID 保持不动
            # （引用挂在 ID 上，正文变化由引用时效比对去拦截）。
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
    """`extract` 任务体：读原件 → 抽取 → 分块 → 落库 → 更新版本状态。

    租约规则（Q65/TA-AI-01；Q70/FA-AI-01 补强）：**每个业务事务边界前持锁
    核验领取代号** —— `assert_leased(lock=True)` 的 `FOR UPDATE` 把任务行锁
    持有到本事务提交，`claim_next()` 的 `SKIP LOCKED` 在此期间根本无法重领
    这条任务，"核验通过后、提交之前被接管"的时序从根上不存在。任务行上的
    条件更新（Q59）只锁得住 ai_jobs 自己，锁不住 chunk 与版本状态。
    `claim_token` 在函数入口快照：任务中途被回收重领时，ORM 对象上的值
    可能已经是新领取者的（identity map）。`claim_token` 为 None 说明调用方
    没走 `claim_next()`（测试/维护直调），没有租约可言，核验自然跳过。
    """

    claim_token = getattr(job, "claim_token", None)

    def _ensure_leased() -> None:
        # 每个业务事务都以这条持锁核验开头：锁与业务写入同事务提交（Q70）。
        if claim_token:
            assert_leased(db, job.id, claim_token=claim_token, lock=True)

    version = db.get(SourceDocumentVersion, job.target_id)
    if version is None:
        raise UploadValidationError(
            "SOURCE_VERSION_NOT_FOUND",
            "任务指向的资料版本不存在",
            context={"version_id": job.target_id},
        )

    _ensure_leased()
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
        # 失败落账同样是业务写入（Q65/TA-AI-01）：失租后不得把"我的 failed"
        # 盖到新领取者正在处理的版本上 —— 让位，错误码随任务体的异常路径丢弃。
        _ensure_leased()
        failed = db.get(SourceDocumentVersion, job.target_id)
        failed.status = "failed"
        failed.error_code = exc.code
        failed.error_message = str(exc)[:MAX_ERROR_MESSAGE_CHARS]
        db.commit()
        raise

    _ensure_leased()
    store_chunks(db, version, chunks)

    _ensure_leased()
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
