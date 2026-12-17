"""P4 审计运行与候选暂存（`AiMcpIntegration.md` §5.7/§5.8）。

四张表是一组：`ai_audit_runs` 是一次 Agent 检查的**快照容器**，
`ai_proposal_batches` / `ai_proposal_items` / `ai_proposal_citations`
是候选暂存链。设计要点：

- **run 是快照不是视图**（AC-AI-26）：启动时把 `max_question_id`、可检索的
  source version ID 列表和五态 status 冻结进行里。之后题库再绑定新资料、
  旧资料被停用，都不改变这次运行能访问的范围 —— 新能力只能通过**新运行**
  获得。搜索/读取/引用校验都以快照为准，不回查实时绑定。
- **候选只进暂存区**（AC-AI-17 的 P4 收窄口径）：`submit_audit_proposals`
  最多写 `ai_proposal_items`（status=pending），正式题目写入/删除/审批
  仍然不存在 —— 接受/驳回是 P5 管理员 REST 的事。
- **幂等是唯一约束兜的底**（AC-AI-28）：批次级 `(run_id, idempotency_key)`
  与条目级 `(run_id, agent_idempotency_key)` 都是唯一索引，重放不产生
  新行，而不是靠"先查后插"的应用层约定。
- **过期是惰性转换**（§5.7）：running 状态超过 7 天无活动，在下一次被
  访问时转成 `expired` —— 只读保留，不再接受新候选。不靠定时任务。
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)

from app.core.database import Base

#: §5.7：运行状态机。expired 是惰性转换的目标态；abandoned 预留给显式放弃。
RUN_STATUSES: tuple[str, ...] = ("running", "completed", "abandoned", "expired")

#: §5.8：候选类型。前三类与 suspected_issue 不依赖原文；
#: 后四类必须携带属于本次运行资料快照的有效 citation（§8.3）。
PROPOSAL_KINDS: tuple[str, ...] = (
    "format_fix",
    "structural_fix",
    "language_fix",
    "factual_fix",
    "answer_fix",
    "generate_explanation",
    "revise_explanation",
    "suspected_issue",
)

#: 需要原文证据的候选类型（§8.3 的强制 citation 名单）。
CITATION_REQUIRED_KINDS: tuple[str, ...] = (
    "factual_fix",
    "answer_fix",
    "generate_explanation",
    "revise_explanation",
)

#: 候选状态（P4 只会写 pending；其余是 P5 审核的产物，枚举先钉住）。
PROPOSAL_STATUSES: tuple[str, ...] = (
    "pending",
    "accepted",
    "rejected",
    "conflict",
    "invalid",
)

#: AC-AI-27：风险标记枚举。带这两个标记的候选不能被批量接受。
RISK_FLAGS: tuple[str, ...] = ("insufficient_evidence", "source_conflict")

#: §5.7：running 运行无活动多少天后过期（惰性判定）。
RUN_EXPIRY_DAYS = 7


class AiAuditRun(Base):
    __tablename__ = "ai_audit_runs"

    id = Column(BigInteger, primary_key=True)
    bank_id = Column(
        Integer,
        ForeignKey("question_banks.id", name="fk_ai_audit_runs_bank_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    #: 发起令牌。所有 run 工具都做属主校验：别人的 run 对外等同于不存在。
    owner_token_id = Column(
        BigInteger,
        ForeignKey(
            "mcp_access_tokens.id", name="fk_ai_audit_runs_owner_token_id", ondelete="SET NULL"
        ),
        nullable=True,
        index=True,
    )
    #: 客户端断点续传键。同一令牌相同 resume key 幂等返回原运行。
    resume_key = Column(String(64), nullable=True)
    status = Column(String(20), nullable=False, default="running")
    #: 启动时的五态快照（§8.1）。kind 门控与跳过解析统计都以它为准。
    source_status = Column(String(20), nullable=False)
    #: 启动时可检索的 source version ID 列表（AC-AI-26 的快照本体）。
    source_version_ids = Column(JSON, nullable=False, default=list)
    #: 启动时的能力矩阵快照。
    capabilities = Column(JSON, nullable=False, default=dict)
    #: 启动时的题目 ID 上界：分页边界稳定，后录入的题目不在本运行内。
    max_question_id = Column(Integer, nullable=False, default=0)
    page_size = Column(Integer, nullable=False, default=20)
    #: 游标 = 已交付到的最后一个 question id（0 = 尚未开始）。Q82 之后
    #: 这是"已交付未确认"的边界：响应丢失时客户端凭已知游标可幂等重取。
    cursor_question_id = Column(Integer, nullable=False, default=0)
    #: 已确认游标 = 服务端进度真正推进到的位置（Q82 确认制分页）。进度
    #: （checked_count / finish 完整性）只在这个可恢复的确认点上推进 ——
    #: 客户端回传上一页 next_cursor 即确认；重传已知旧游标则幂等重取同页。
    confirmed_cursor_question_id = Column(Integer, nullable=False, default=0)
    #: 启动时冻结的快照题目总数（Q87）：进度分母不随运行中的删除/移库
    #: 缩水；消失的题目用 missing_question_count 单独披露。
    snapshot_question_count = Column(Integer, nullable=False, default=0)
    is_partial = Column(Boolean, nullable=False, default=False)
    #: Agent 的最终汇总（finish_bank_audit 传入，服务端不信任也不清洗它）。
    summary = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_activity_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'abandoned', 'expired')",
            name="ck_ai_audit_runs_status",
        ),
        #: 同一令牌内 resume key 幂等；NULL 键不参与唯一性。
        UniqueConstraint(
            "owner_token_id", "resume_key", name="uq_ai_audit_runs_resume_key"
        ),
        Index("ix_ai_audit_runs_bank", "bank_id"),
        Index("ix_ai_audit_runs_id", "id"),
    )


class AiAuditRunQuestion(Base):
    """运行启动时的**题目成员快照**（Q91）。

    只按 ID 记录成员，`question_id` **不带题目外键** —— 题目此后被删除
    或移出题库时成员行必须保留，由 `missing_question_count` 单独披露
    （外键会让删除被 RESTRICT 卡住或级联抹掉披露依据）。成员在
    `start_run` 用 `INSERT … SELECT` 一次性冻结，之后取页、计数与
    完整性判定都以本表为准：运行中途移入的低 ID 题目不在成员里，
    永远进不了旧 run（Q91）。
    """

    __tablename__ = "ai_audit_run_questions"

    run_id = Column(
        BigInteger,
        ForeignKey(
            "ai_audit_runs.id", name="fk_ai_audit_run_questions_run_id", ondelete="CASCADE"
        ),
        nullable=False,
        primary_key=True,
    )
    question_id = Column(Integer, nullable=False, primary_key=True)


class AiProposalBatch(Base):
    __tablename__ = "ai_proposal_batches"

    id = Column(BigInteger, primary_key=True)
    run_id = Column(
        BigInteger,
        ForeignKey(
            "ai_audit_runs.id", name="fk_ai_proposal_batches_run_id", ondelete="CASCADE"
        ),
        nullable=False,
        index=True,
    )
    token_id = Column(
        BigInteger,
        ForeignKey(
            "mcp_access_tokens.id", name="fk_ai_proposal_batches_token_id", ondelete="SET NULL"
        ),
        nullable=True,
    )
    #: 批次级幂等键（AC-AI-28）：重复提交整个批次返回原结果，不产生新行。
    idempotency_key = Column(String(64), nullable=True)
    item_count = Column(Integer, nullable=False, default=0)
    #: 首调时的逐项结果存档（含 rejected / duplicate）—— 同键重放时
    #: 原样返回，而不是只还原 staged 行（Q78）。
    item_results = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("run_id", "idempotency_key", name="uq_ai_proposal_batches_key"),
        Index("ix_ai_proposal_batches_id", "id"),
    )


class AiProposalItem(Base):
    __tablename__ = "ai_proposal_items"

    id = Column(BigInteger, primary_key=True)
    batch_id = Column(
        BigInteger,
        ForeignKey(
            "ai_proposal_batches.id", name="fk_ai_proposal_items_batch_id", ondelete="CASCADE"
        ),
        nullable=False,
        index=True,
    )
    run_id = Column(
        BigInteger,
        ForeignKey(
            "ai_audit_runs.id", name="fk_ai_proposal_items_run_id", ondelete="CASCADE"
        ),
        nullable=False,
        index=True,
    )
    bank_id = Column(Integer, nullable=True)
    question_id = Column(
        Integer,
        ForeignKey(
            "questions.id", name="fk_ai_proposal_items_question_id", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    kind = Column(String(30), nullable=False)
    #: Agent 声明它读取题目时的基线哈希；P5 审批时重算比对（409 QUESTION_CHANGED）。
    base_question_hash = Column(String(64), nullable=True)
    before_snapshot = Column(JSON, nullable=True)
    after_payload = Column(JSON, nullable=True)
    summary = Column(Text, nullable=True)
    evidence_type = Column(String(30), nullable=True)
    risk_flags = Column(JSON, nullable=False, default=list)
    #: 提交时的确定性校验结果快照（含当时的 rule issues）。
    validation_result = Column(JSON, nullable=False, default=dict)
    status = Column(String(20), nullable=False, default="pending")
    #: 条目级幂等键（AC-AI-28）。
    agent_idempotency_key = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    reviewed_by = Column(
        BigInteger,
        ForeignKey("users.id", name="fk_ai_proposal_items_reviewed_by", ondelete="SET NULL"),
        nullable=True,
    )
    review_comment = Column(Text, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    #: 实际应用到题目的最终载荷（含人工「编辑后接受」的改动）。agent 的
    #: `after_payload` 是原始提案，人工最终写了什么必须单独留痕（Q153 审计）。
    applied_payload = Column(JSON, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "kind IN ('format_fix','structural_fix','language_fix','factual_fix',"
            "'answer_fix','generate_explanation','revise_explanation','suspected_issue')",
            name="ck_ai_proposal_items_kind",
        ),
        CheckConstraint(
            "status IN ('pending','accepted','rejected','conflict','invalid')",
            name="ck_ai_proposal_items_status",
        ),
        UniqueConstraint(
            "run_id", "agent_idempotency_key", name="uq_ai_proposal_items_agent_key"
        ),
        Index("ix_ai_proposal_items_question", "question_id"),
        Index("ix_ai_proposal_items_id", "id"),
    )


class AiProposalCitation(Base):
    __tablename__ = "ai_proposal_citations"

    id = Column(BigInteger, primary_key=True)
    item_id = Column(
        BigInteger,
        ForeignKey(
            "ai_proposal_items.id", name="fk_ai_proposal_citations_item_id", ondelete="CASCADE"
        ),
        nullable=False,
        index=True,
    )
    chunk_id = Column(
        Integer,
        ForeignKey(
            "source_chunks.id", name="fk_ai_proposal_citations_chunk_id", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    #: 提交时的版本快照值（P5 审批时还要核对该版本仍在运行快照内）。
    source_version_id = Column(Integer, nullable=False)
    #: 提交时正文的逐字哈希快照（Q105 迁移 042；Q123 起取自**实际正文**
    #: 现场重算，不再复制 chunk 行的历史哈希）。审批在 chunk 行锁内用
    #: 当前正文重算比对，发现"版本没变但正文被重建原地改写"的变更。
    chunk_content_hash = Column(String(64), nullable=True)
    #: 快照的算法身份（Q123，迁移 044）：值为 `source_extract.LITERAL_HASH_ALGO`
    #: 表示摘要取自实际正文的逐字 SHA-256；NULL 表示 044 之前落库、口径
    #: 不可证明的历史快照 —— 审批一律拒绝（CITATION_HASH_LEGACY）并走
    #: 驳回重提流程，绝不回填成当前正文哈希（那会把旧证据伪装成新证据）。
    chunk_content_hash_algo = Column(String(32), nullable=True)
    ordinal = Column(Integer, nullable=False, default=0)
    #: Agent 给的原文摘录（供审核页对照，不是审计表 —— AC-AI-19 约束的是
    #: `mcp_audit_events`，暂存引用本来就要求保存原文定位与摘录）。
    excerpt = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_ai_proposal_citations_id", "id"),
    )


class AiProposalDeletion(Base):
    """待审候选**物理删除**的留痕（`DELETE /ai-review/proposals/{item_id}`）。

    管理员从审核队列删除一条 pending 候选时，`ai_proposal_items` 行与其
    `ai_proposal_citations` 引用全部消失（citations 外键 CASCADE），删除动作
    本身在审核链上此前毫无记录。本表把「谁、何时、删了哪一条、删了什么」
    固化为不可变快照。

    设计取舍：

    - **不设外键**。留痕的语义是"被引用的行删掉之后仍然可读"：若对
      `ai_proposal_items`/`ai_audit_runs` 建 `SET NULL`/`CASCADE`，恰好会在
      删除（或后续清理）把定位信息抹掉，违背留痕目的。`item_id`/`run_id`/
      `question_id` 只作普通列保存，不参与引用完整性。
    - **同一事务**。`delete_proposal` 把本行 INSERT 与候选行 DELETE 放在
      一个事务里提交：留痕写不进去，删除随之回滚，不留"删了没记"的窗口。
    - 字段只复制删除瞬间的值，之后不再回查被删行（它已不存在）。
    """

    __tablename__ = "ai_proposal_deletions"

    id = Column(BigInteger, primary_key=True)
    #: 被删候选的可追溯标识。`item_id` 在 `ai_proposal_items` 内已不存在。
    item_id = Column(BigInteger, nullable=False, index=True)
    run_id = Column(BigInteger, nullable=True, index=True)
    batch_id = Column(BigInteger, nullable=True)
    question_id = Column(Integer, nullable=True, index=True)
    kind = Column(String(30), nullable=True)
    #: 删除瞬间的候选状态（当前只允许 pending，仍原样留存以备口径收紧）。
    status = Column(String(20), nullable=False)
    #: 被删内容摘要/全文：Agent 的原始提案与基线。
    base_question_hash = Column(String(64), nullable=True)
    agent_idempotency_key = Column(String(64), nullable=True)
    summary = Column(Text, nullable=True)
    before_snapshot = Column(JSON, nullable=True)
    after_payload = Column(JSON, nullable=True)
    risk_flags = Column(JSON, nullable=True)
    validation_result = Column(JSON, nullable=True)
    #: 被删候选的暂存引用快照（chunk 定位 + 摘录），随候选一并消失前的固化。
    citations = Column(JSON, nullable=True)
    #: 操作人（管理员 user id）。不建外键：管理员账号被删除后留痕仍需可读。
    admin_user_id = Column(BigInteger, nullable=False, index=True)
    deleted_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_ai_proposal_deletions_id", "id"),
        Index("ix_ai_proposal_deletions_deleted_at", "deleted_at"),
    )
