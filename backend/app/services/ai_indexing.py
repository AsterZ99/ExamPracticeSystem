"""Embedding profile 管理与向量写入（`AiMcpIntegration.md` §5.5、§6.3；AC-AI-09、AC-AI-13）。

分工：`ai_embedding` 负责"怎么跟模型说话"，这里负责"什么时候可以说、写完存哪里、
什么时候换 profile"。

**五条硬约束，都在这个模块里落实：**

1. **探针通过才允许写索引**（AC-AI-09）。写任何向量之前先跑一次维度探针，
   探针失败就一个字节都不写 —— 而不是先写一半再发现维度不对。
2. **只重算文本变了的 chunk**（§6.3）。每个向量行留 `text_hash`（模板渲染后的文本哈希），
   哈希没变的 chunk 直接跳过，连 chunk ID 都不动 —— P4 之后的引用挂在 chunk ID 上。
   因此重跑索引是幂等的，中断后重试会从断点续跑而不是重头再来。
3. **每批一个事务**（§5.6「每条任务独立事务」的细化）。失败时已完成的批次留在库里，
   但版本状态**不会**变成 `ready` —— 这就是 AC-AI-10 要的「不产生半成品 ready 状态」。
4. **重建新 profile 时不动版本状态**（§5.5、AC-AI-13）。`status='ready'` 是"可检索"的依据；
   重建过程中把它改成 `indexing`，会让**老 profile 在新索引验收之前就无法服务**，
   正好违反「旧索引至少保留到新索引验收完成」。所以版本状态的升降只发生在
   `process_index()`（它用的必然是当前 active profile），`rebuild_profile()` 一律不碰。

原子切换写在 `activate_profile()` 里：清旧、设新、同一个事务。
部分唯一索引 `uq_embedding_profiles_single_active` 会拒绝"先设后清"的顺序，
这是**故意的** —— 顺序写错应当当场撞约束，而不是出现两个 active profile。

**第五条约束：启用前先核验覆盖度**（Q57/AUD-AI-07）。目标 profile 必须对
每个可检索版本的**全部当前 chunk** 都有向量、且 `text_hash` 与当前模板一致，
否则 `activate_profile()` 拒绝启用（`EMBEDDING_PROFILE_INCOMPLETE`）。
"只覆盖了一部分"是不会有报错的：检索照常返回，只是少了一半证据、语义还是旧的 ——
这类静默故障只能在启用这个唯一入口上拦住。因此 `rebuild_profile()` 只负责写，
`activate_profile()` 只负责把关，两件事不揉在一起。
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.embedding import (
    EMBEDDING_DIMENSION,
    ChunkEmbedding,
    EmbeddingDimensionError,
    EmbeddingProfile,
    coerce_vector,
)
from app.models.ai_job import (
    AI_JOB_ACTIVE_STATUSES,
    AI_JOB_EXTRACT_FAMILY,
    AiJob,
)
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocumentVersion
from app.services import ai_embedding, ai_jobs, ai_search
from app.services.ai_embedding import EmbeddingConfig, EmbeddingError
from app.services.ai_jobs import JobOutcome, assert_leased
from app.services.upload_limits import UploadValidationError

#: 模板里的文本占位符。其它 `str.format` 占位符一律不允许 ——
#: 模板来自配置，让它能引用任意变量只会引入一类没必要的注入面。
TEXT_PLACEHOLDER = "{text}"

#: 初始模板。**改这两个值等于改向量语义**，必须新建 profile 并全量重建（§5.5）。
#: 查询侧给一句任务说明是 Qwen3-Embedding 这类模型的推荐用法；
#: 真正的措辞应当在 AC-AI-09 拿到实际模型输出后再定，这里只是一个**可跑的起点**。
DEFAULT_QUERY_TEMPLATE = "任务：找出能回答下面这个查询的原文段落。\n查询：{text}"
DEFAULT_DOCUMENT_TEMPLATE = "{text}"

#: profile 的默认提供方。
DEFAULT_PROVIDER = "llama.cpp"

#: 失败信息入库前的截断长度（只存说明，不存原文）。
MAX_ERROR_MESSAGE_CHARS = 500

#: 覆盖核验的错误信息里最多列出几个受影响的版本 ID（只影响信息长度，不影响判定）。
MAX_REPORTED_COVERAGE_VERSIONS = 20

#: 注入式 embedder 的签名：文本进，(向量, 耗时毫秒) 出。
Embedder = Callable[[str], tuple[list[float], float]]


@dataclass(frozen=True)
class IndexOutcome:
    """一次索引的结果。`reused` 是不必重算的（文本哈希未变）。"""

    total_chunks: int
    embedded: int
    reused: int
    embedding_ms: float

    @property
    def written(self) -> int:
        return self.embedded + self.reused


def render_template(template: str, text: str) -> str:
    """按 profile 的模板渲染待嵌入文本。"""

    if TEXT_PLACEHOLDER not in template:
        raise ValueError(f"模板必须包含 {TEXT_PLACEHOLDER} 占位符：{template!r}")
    return template.replace(TEXT_PLACEHOLDER, text)


def text_hash(text: str) -> str:
    """待嵌入文本的哈希，用于判断"这个 chunk 的向量是不是还算数"（§6.3）。"""

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def create_profile(
    db: Session,
    *,
    model_name: str,
    model_fingerprint: str,
    provider: str = DEFAULT_PROVIDER,
    dimension: int = EMBEDDING_DIMENSION,
    distance_metric: str = "cosine",
    query_template: str = DEFAULT_QUERY_TEMPLATE,
    document_template: str = DEFAULT_DOCUMENT_TEMPLATE,
) -> EmbeddingProfile:
    """登记一个 profile，**一律是未启用状态**。

    这里刻意不提供 `is_active` 参数：新建就直接激活会在已有 active profile 时
    撞上 `uq_embedding_profiles_single_active`，调用方拿到的是一个原始
    IntegrityError，而不是"你应该先重建、验收、再用 activate_profile() 切换"
    这条流程。把错误变得不可能发生，比把错误信息写清楚更省事。
    """

    if dimension != EMBEDDING_DIMENSION:
        raise EmbeddingError(
            ai_embedding.EMBEDDING_DIMENSION_MISMATCH,
            f"profile 维度 {dimension} 与数据库列 halfvec({EMBEDDING_DIMENSION}) 不一致；"
            "禁止截断或补零（§5.5）。要换维度必须改迁移并重新验收。",
            context={"requested": dimension, "column": EMBEDDING_DIMENSION},
        )
    for template, label in (
        (query_template, "query_template"),
        (document_template, "document_template"),
    ):
        if TEXT_PLACEHOLDER not in template:
            raise ValueError(f"{label} 必须包含 {TEXT_PLACEHOLDER}")
    if distance_metric != "cosine":
        # 迁移 033 只为 embedding 列建了 halfvec_cosine_ops 的 HNSW 索引，
        # 别的距离算法没有可用索引，会静默退化成顺序扫描。
        raise ValueError(
            f"当前只支持 cosine：{distance_metric} 没有对应索引，会退化成顺序扫描"
        )

    profile = EmbeddingProfile(
        provider=provider,
        model_name=model_name,
        model_fingerprint=model_fingerprint,
        dimension=dimension,
        distance_metric=distance_metric,
        query_template=query_template,
        document_template=document_template,
        is_active=False,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


@dataclass(frozen=True)
class ProfileCoverage:
    """一个 profile 对**全部可检索版本**的覆盖情况（Q57/AUD-AI-07）。

    `complete` 的判据是"没有不完整的版本"，而不是计数为零 —— 一份可检索版本
    如果连 chunk 都没有，它同样算不完整：抽不出正文不等于"都覆盖了"。
    """

    profile_id: int
    version_ids: tuple[int, ...]
    total_chunks: int
    missing_chunks: int
    outdated_chunks: int
    incomplete_version_ids: tuple[int, ...]

    @property
    def complete(self) -> bool:
        return not self.incomplete_version_ids

    @property
    def shortfall(self) -> int:
        return self.missing_chunks + self.outdated_chunks


def profile_coverage(db: Session, profile: EmbeddingProfile) -> ProfileCoverage:
    """核验 profile 对每个可检索版本的**全部当前 chunk** 都有新鲜向量。

    「可检索版本」的口径来自 `ai_search.retrievable_version_ids()`（已启用绑定 +
    抽取完成）—— 与检索实际会碰到的集合一致。没有可检索版本时返回"完整"：
    空集上的覆盖核验没有意义，也不该拦住第一次启用。

    两条判据，缺一不可：

    - **每一条 chunk 都有向量行**。三条里只索引了一条，检索就静默少三分之二证据；
    - **`text_hash` 与当前模板渲染出来的文本一致**。改了 `document_template`
      却沿用旧向量，检索照常返回结果，只是语义全错 —— 这是唯一能探到它的地方。

    这里比检索热路径上的判定更严：那边只比向量**条数**（一条带索引的 GROUP BY，
    热路径上必须便宜），这边还要在 Python 里逐条重渲染模板。启用是管理员的
    **一次性动作**，而它恰恰是"旧语义向量被当成新语义用"的唯一入口，值得多花这一遍。
    """

    version_ids = ai_search.retrievable_version_ids(db)
    if not version_ids:
        return ProfileCoverage(profile.id, (), 0, 0, 0, ())

    rows = db.execute(
        select(
            SourceChunk.source_version_id,
            SourceChunk.content,
            ChunkEmbedding.text_hash,
        )
        .outerjoin(
            ChunkEmbedding,
            (ChunkEmbedding.chunk_id == SourceChunk.id)
            & (ChunkEmbedding.profile_id == profile.id),
        )
        .where(SourceChunk.source_version_id.in_(list(version_ids)))
    ).all()

    missing = outdated = 0
    seen: set[int] = set()
    bad_versions: set[int] = set()
    for version_id, content, stored_hash in rows:
        version_id = int(version_id)
        seen.add(version_id)
        if stored_hash is None:
            missing += 1
            bad_versions.add(version_id)
        elif stored_hash != text_hash(render_template(profile.document_template, content)):
            outdated += 1
            bad_versions.add(version_id)

    # 一条 chunk 都没有的可检索版本同样是缺口（见 `complete` 的说明）。
    bad_versions.update(version_id for version_id in version_ids if version_id not in seen)
    return ProfileCoverage(
        profile_id=profile.id,
        version_ids=version_ids,
        total_chunks=len(rows),
        missing_chunks=missing,
        outdated_chunks=outdated,
        incomplete_version_ids=tuple(sorted(bad_versions)),
    )


def activate_profile(db: Session, profile_id: int) -> EmbeddingProfile:
    """把一个 profile 切成当前启用（§5.5「完成后原子切换 active profile」）。

    两条语句、一个事务：**先清后设**。反过来的话第二条语句会先撞上
    `uq_embedding_profiles_single_active`。老 profile 的行与它的向量都不动。

    **启用前先核验覆盖度**（Q57/AUD-AI-07）：目标 profile 必须对每个可检索版本的
    全部当前 chunk 都有新鲜向量，否则拒绝启用。缺向量时启用不会报错，只会让检索
    静默缺行 —— 那正是最难发现的一类故障。第一次启用前会覆盖不全，
    所以正确的顺序是 `create_profile()` → `rebuild_profile()` → `activate_profile()`
    （§5.5 的"重建、验收、再切换"本来就要求这个顺序）。

    已经是 active 的 profile 直接返回，不重复核验。
    """

    profile = db.get(EmbeddingProfile, profile_id)
    if profile is None:
        raise UploadValidationError(
            "EMBEDDING_PROFILE_NOT_FOUND",
            "要启用的 embedding profile 不存在",
            context={"profile_id": profile_id},
        )
    if not profile.is_active:
        coverage = profile_coverage(db, profile)
        if not coverage.complete:
            raise UploadValidationError(
                "EMBEDDING_PROFILE_INCOMPLETE",
                "目标 profile 尚未覆盖全部可检索资料的向量，启用会让检索静默缺行；"
                "请先 rebuild_profile() 重建再切换",
                context={
                    "profile_id": profile_id,
                    "retrievable_version_count": len(coverage.version_ids),
                    "incomplete_version_count": len(coverage.incomplete_version_ids),
                    "missing_chunks": coverage.missing_chunks,
                    "outdated_chunks": coverage.outdated_chunks,
                    "incomplete_version_ids": list(coverage.incomplete_version_ids)[
                        :MAX_REPORTED_COVERAGE_VERSIONS
                    ],
                },
            )
        db.execute(
            update(EmbeddingProfile)
            .where(EmbeddingProfile.is_active.is_(True))
            .values(is_active=False)
        )
        db.execute(
            update(EmbeddingProfile)
            .where(EmbeddingProfile.id == profile_id)
            .values(is_active=True)
        )
        db.commit()
        db.refresh(profile)
    return profile


# --------------------------------------------------------------------------- 索引


def _guard_vector(vector: Sequence[float], *, context: dict | None = None) -> list[float]:
    """把任何来源的向量拉进统一的维度守卫，错误码与真调用一致。

    `ai_embedding` 那条路已经在响应解析里校验过；注入式 embedder（测试替身）
    不走那条路，所以这里再兜一层。**没有这一层，维度错误会以
    `EmbeddingDimensionError` 冒到 `ai_jobs`，被记成 `AI_JOB_UNEXPECTED`** ——
    排查的人只会看到"未预期的错误"，看不出是维度不对。
    """

    try:
        return coerce_vector(vector, EMBEDDING_DIMENSION)
    except EmbeddingDimensionError as exc:
        raise EmbeddingError(
            ai_embedding.EMBEDDING_DIMENSION_MISMATCH, str(exc), context=context or {}
        ) from exc


def probe_dimension(
    config: EmbeddingConfig | None = None, embedder: Embedder | None = None
) -> int:
    """跑一次维度探针（AC-AI-09）。

    探针走与批量调用**同一个注入点**，所以测试换成替身时这一步依然会跑，
    维度守卫不会被绕过 —— 否则"探针通过才允许写索引"就成了只在生产生效的规矩。
    """

    if embedder is None:
        return ai_embedding.probe_dimension(config=config)
    vector, _ = embedder("维度探针")
    return len(_guard_vector(vector, context={"stage": "probe"}))


def index_chunks(
    db: Session,
    *,
    chunks: Sequence[SourceChunk],
    profile: EmbeddingProfile,
    config: EmbeddingConfig | None = None,
    embedder: Embedder | None = None,
    probe: bool = True,
    lease_check: Callable[[], None] | None = None,
    lease_lock: Callable[[], None] | None = None,
) -> IndexOutcome:
    """把一批 chunk 的向量补齐到 `profile` 下（幂等；每批一个事务）。

    `lease_check`（Q65/TA-AI-01）：**每个批次开始前**调用一次 —— 嵌入调用
    可能很慢，逐批核验保证"失租即停"，最多多算一个批次（这是**非锁**的
    廉价早停：失租就没必要再花这次嵌入调用的钱）。

    `lease_lock`（Q70/FA-AI-01）：**嵌入调用结束之后、upsert 之前**取得
    任务行锁（`assert_leased(lock=True)`，`FOR UPDATE` 持有到本批 commit）。
    在耗时调用**之前**取锁会把它横跨整个嵌入调用持着——心跳线程对同一行
    的 UPDATE 会被堵死，超过心跳期限的合法长任务反而会被当成掉线残局；
    在调用**之后**取锁，锁只覆盖 upsert + commit 的毫秒级窗口，而"嵌入
    期间被接管"的时序由锁核验的 token 谓词在提交前拦下。索引本身靠
    `text_hash` 幂等续跑，中断不产生半成品 ready 状态。
    """

    if probe:
        # 探针通过才允许写索引：失败会在这一行上抛，下面一句都还没执行。
        probe_dimension(config, embedder)

    if not chunks:
        return IndexOutcome(total_chunks=0, embedded=0, reused=0, embedding_ms=0.0)

    existing = {
        row.chunk_id: row.text_hash
        for row in db.query(ChunkEmbedding)
        .filter(
            ChunkEmbedding.profile_id == profile.id,
            ChunkEmbedding.chunk_id.in_([chunk.id for chunk in chunks]),
        )
        .all()
    }

    pending: list[tuple[SourceChunk, str, str]] = []
    reused = 0
    for chunk in chunks:
        text = render_template(profile.document_template, chunk.content)
        digest = text_hash(text)
        if existing.get(chunk.id) == digest:
            reused += 1
            continue
        pending.append((chunk, text, digest))

    if not pending:
        return IndexOutcome(
            total_chunks=len(chunks), embedded=0, reused=reused, embedding_ms=0.0
        )

    effective = None if embedder is not None else ai_embedding.require_available(config)
    batch_size = max(1, effective.batch_size) if effective is not None else 1

    embedded = 0
    embedding_ms = 0.0
    for start in range(0, len(pending), batch_size):
        if lease_check is not None:
            # Q65/TA-AI-01：逐批核验租约 —— 失租立即停止，不让旧 worker 继续写向量。
            lease_check()
        window = pending[start : start + batch_size]
        texts = [text for _, text, _ in window]
        if effective is None:
            vectors: list[list[float]] = []
            for text in texts:
                vector, elapsed = embedder(text)  # type: ignore[misc] - effective 为 None 时 embedder 必非 None
                vectors.append(_guard_vector(vector, context={"profile_id": profile.id}))
                embedding_ms += elapsed
        else:
            batch = ai_embedding.embed_texts(texts, config=effective)
            vectors = batch.vectors
            embedding_ms += batch.embedding_ms

        if lease_lock is not None:
            # Q70/FA-AI-01：嵌入结果到手后、写入前取得任务行锁并持有到本批
            # commit —— "嵌入期间被接管"的批次在这里被拦下，一个向量都写不进。
            lease_lock()
        _upsert_rows(db, profile=profile, window=window, vectors=vectors)
        # 每批一个事务：失败时这一批之前的结果仍在库里，重试靠 text_hash 续跑。
        db.commit()
        embedded += len(window)

    return IndexOutcome(
        total_chunks=len(chunks),
        embedded=embedded,
        reused=reused,
        embedding_ms=embedding_ms,
    )


def _upsert_rows(
    db: Session,
    *,
    profile: EmbeddingProfile,
    window: Sequence[tuple[SourceChunk, str, str]],
    vectors: Sequence[Sequence[float]],
) -> None:
    rows = {
        row.chunk_id: row
        for row in db.query(ChunkEmbedding)
        .filter(
            ChunkEmbedding.profile_id == profile.id,
            ChunkEmbedding.chunk_id.in_([chunk.id for chunk, _, _ in window]),
        )
        .all()
    }
    for position, (chunk, _, digest) in enumerate(window):
        row = rows.get(chunk.id)
        if row is None:
            db.add(
                ChunkEmbedding(
                    chunk_id=chunk.id,
                    profile_id=profile.id,
                    text_hash=digest,
                    embedding=list(vectors[position]),
                )
            )
        else:
            row.text_hash = digest
            row.embedding = list(vectors[position])


def index_version(
    db: Session,
    version_id: int,
    *,
    profile: EmbeddingProfile,
    config: EmbeddingConfig | None = None,
    embedder: Embedder | None = None,
    probe: bool = True,
    lease_check: Callable[[], None] | None = None,
    lease_lock: Callable[[], None] | None = None,
) -> IndexOutcome:
    """把一个资料版本的全部 chunk 补齐到 `profile` 下。"""

    chunks = (
        db.query(SourceChunk)
        .filter(SourceChunk.source_version_id == version_id)
        .order_by(SourceChunk.ordinal, SourceChunk.id)
        .all()
    )
    return index_chunks(
        db,
        chunks=chunks,
        profile=profile,
        config=config,
        embedder=embedder,
        probe=probe,
        lease_check=lease_check,
        lease_lock=lease_lock,
    )


def rebuild_profile(
    db: Session,
    profile: EmbeddingProfile,
    *,
    config: EmbeddingConfig | None = None,
    embedder: Embedder | None = None,
) -> IndexOutcome:
    """给一个 profile 全量重建（§5.5）。

    **不碰任何版本状态**：新 profile 建成之前，当前 active profile 的检索必须照常工作
    （"旧 profile 至少保留到新索引验收完成"）。调用方在验收通过后再 `activate_profile()`。
    """

    versions = (
        db.query(SourceDocumentVersion.id)
        .join(SourceChunk, SourceChunk.source_version_id == SourceDocumentVersion.id)
        .distinct()
        .order_by(SourceDocumentVersion.id)
        .all()
    )
    total = embedded = reused = 0
    embedding_ms = 0.0
    first = True
    for (version_id,) in versions:
        # 探针只在整轮开头跑一次：它验的是"模型与配置对不对"，不是每个版本各验一遍。
        outcome = index_version(
            db,
            int(version_id),
            profile=profile,
            config=config,
            embedder=embedder,
            probe=first,
        )
        first = False
        total += outcome.total_chunks
        embedded += outcome.embedded
        reused += outcome.reused
        embedding_ms += outcome.embedding_ms
    return IndexOutcome(
        total_chunks=total, embedded=embedded, reused=reused, embedding_ms=embedding_ms
    )


# --------------------------------------------------------------------------- 任务体


def process_index(
    db: Session,
    job,
    *,
    config: EmbeddingConfig | None = None,
    embedder: Embedder | None = None,
) -> JobOutcome:
    """`index` 任务体：维护版本状态，并把异常转成带码的结构化失败。

    它用的必然是当前 active profile —— 换 profile 的重建不走队列，走
    `rebuild_profile()` + `activate_profile()`（§5.5 的验收后切换）。

    `config` / `embedder` 是给测试与 worker 注入用的：不给就走真实服务
    （`ai_embedding`），给了就用注入的实现 —— 于是"worker 把 `index` 任务
    跑通"这件事可以在没有 llama.cpp 的环境里被验证。

    两道并发守卫（Q65/TA-AI-01、Q66/TA-AI-02；Q70/FA-AI-01 补强）：

    - **忙碌守卫**：同版本上还有抽取族任务在途、且版本状态不是 `ready`
      （抽取正在改写 chunk）时，本任务**让位重试**（`AI_JOB_VERSION_BUSY`，
      带重试额度地重新排队）。「抽取成功 → 排索引」的合法交接不在其列：
      交接发生时抽取方的业务写入已全部提交，版本状态正是 `ready` ——
      守卫据此区分"前置还没干完"与"前置干完了、只差收尾"。
    - **租约守卫**：每个业务事务边界（含逐批向量写入）前核验领取代号；
      向量批次在**嵌入调用之后、upsert 之前**取得任务行锁（持有到本批
      commit），失租抛 `LeaseLostError` 立即中止，不让被回收重领的旧
      worker 继续写向量或改状态。
    """

    # `getattr` 兜底：生产任务体恒是 ORM `AiJob`（有该列），测试桩可能是
    # 更窄的 FakeJob —— 没有该属性等价于"没领过，无租约可验"。
    claim_token = getattr(job, "claim_token", None)

    def _ensure_leased(*, lock: bool = False) -> None:
        if claim_token:
            assert_leased(db, job.id, claim_token=claim_token, lock=lock)

    def _lease_check() -> None:
        # 非锁早停：嵌入调用之前看一眼，失租就不浪费这次调用（Q65）。
        _ensure_leased()

    def _lease_lock() -> None:
        # 持锁栅栏：嵌入之后、upsert 之前取得，持有到本批 commit（Q70）。
        _ensure_leased(lock=True)

    version = db.get(SourceDocumentVersion, job.target_id)
    if version is None:
        raise UploadValidationError(
            "SOURCE_VERSION_NOT_FOUND",
            "任务指向的资料版本不存在",
            context={"version_id": job.target_id},
        )

    busy_query = db.query(AiJob).filter(
        AiJob.target_id == job.target_id,
        AiJob.job_type.in_(sorted(AI_JOB_EXTRACT_FAMILY)),
        AiJob.status.in_(AI_JOB_ACTIVE_STATUSES),
    )
    job_id = getattr(job, "id", None)
    if job_id is not None:
        busy_query = busy_query.filter(AiJob.id != job_id)
    busy = busy_query.first()
    if busy is not None and version.status != "ready":
        raise UploadValidationError(
            ai_jobs.AI_JOB_VERSION_BUSY,
            f"同一版本上已有在途的 {busy.job_type} 任务（id={busy.id}）正在改写"
            "抽取产物，本任务延后重试",
            context={"busy_job_id": busy.id, "busy_job_type": busy.job_type},
        )

    profile = (
        db.query(EmbeddingProfile)
        .filter(EmbeddingProfile.is_active.is_(True))
        .order_by(EmbeddingProfile.id)
        .first()
    )
    if profile is None:
        raise UploadValidationError(
            "EMBEDDING_PROFILE_MISSING",
            "尚无可用的 embedding profile，无法建立向量",
            context={"version_id": version.id},
        )

    _ensure_leased(lock=True)
    version.status = "indexing"
    version.error_code = None
    version.error_message = None
    db.commit()

    try:
        outcome = index_version(
            db,
            version.id,
            profile=profile,
            config=config,
            embedder=embedder,
            lease_check=_lease_check,
            lease_lock=_lease_lock,
        )
    except (EmbeddingError, UploadValidationError, ValueError) as exc:
        code = getattr(exc, "code", "EMBEDDING_INVALID_CONFIG")
        # 失败落账也是业务写入（Q65/TA-AI-01；Q70/FA-AI-01）：**先回滚**失败
        # 事务 —— 它可能已经污染了会话，而且任何先取的锁都会被回滚释放 ——
        # 再在**新事务**里持锁核验租约，失租让位，落账才写入。
        db.rollback()
        _ensure_leased(lock=True)
        _mark_failed(db, version.id, code, str(exc))
        # `ai_jobs` 只认识 `UploadValidationError` 这一种带码错误（它刻意不引入业务类型），
        # 所以在这里转一次，让错误码落到 job 行上而不是变成 AI_JOB_UNEXPECTED。
        raise UploadValidationError(code, str(exc), context=getattr(exc, "context", None)) from exc

    # 半成品绝不置 ready：所有 chunk（含复用）都有向量了才会走到这里。
    _ensure_leased(lock=True)
    version.status = "ready"
    version.error_code = None
    version.error_message = None
    db.commit()

    return JobOutcome(
        total_units=outcome.total_chunks,
        completed_units=outcome.written,
        failed_units=0,
    )


def _mark_failed(db: Session, version_id: int, code: str, message: str) -> None:
    """失败落账：把错误码写到版本行上（Q70/FA-AI-01 调整）。

    ⚠️ 不再内部 `rollback()` —— 调用方必须**先回滚失败事务**，再在新事务里
    持锁核验租约之后调用本函数。旧的"核验 → 内部回滚 → 写失败状态"顺序
    会用自己的回滚把刚取得的行锁释放掉，核验形同虚设（第四轮审计点名的
    直接窗口）。
    """

    fresh = db.get(SourceDocumentVersion, version_id)
    if fresh is None:  # pragma: no cover - 版本行不该消失
        return
    fresh.status = "failed"
    fresh.error_code = code
    fresh.error_message = message[:MAX_ERROR_MESSAGE_CHARS]
    db.commit()
