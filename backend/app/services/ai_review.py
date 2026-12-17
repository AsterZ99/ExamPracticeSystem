"""P5 管理员审核与正式引用（`AiMcpIntegration.md` §5.9）。

P4 把 Agent 的修改建议暂存在 `ai_proposal_items`（status=pending）；
本服务是**唯一**把暂存候选变成正式题目变更（或驳回）的入口，对应
AC-AI-29～33：

- **AC-AI-29**：单项决策支持 `accept`（按候选原样接受）、
  `accept_edited`（管理员改过载荷后接受）与 `reject`；候选详情带
  before/after 字段 diff 与结构化原文引用（含 chunk 定位）。
- **AC-AI-30（409 冲突保护）**：接受前重算 `base_question_hash` 与
  Agent 提交时声明的基线比对 —— 题目在 Agent 读取后被修改过，则把
  候选置为 `conflict` 并抛 `QUESTION_CHANGED`（REST 层映射 409），
  绝不把旧载荷盖到新内容上。
- **AC-AI-31（批量逐项事务）**：批量决策逐项 SAVEPOINT，单项失败
  （冲突/风控限制/已决）只影响该项，其余项照常落定，逐项结果返回。
- **AC-AI-32（同事务一致 + 缓存失效）**：接受时修改正式题、把暂存
  引用复制为正式 `question_source_citations`、失效统计缓存，三件事
  在**同一事务**里提交。
- **AC-AI-33（历史快照不变）**：接受只改 `questions` 当前行；
  `exam_sessions.question_snapshot` / `attempts.question_snapshot`
  是开考时冻结的副本，本服务不触碰它们（不变性由测试证明）。

校验语义与暂存入口**同源**：`after` 白名单/嵌套结构/确定性规则复核
直接复用 `ai_audit` 的 `_AFTER_FIELD_TYPES` / `_after_structure_issues` /
`_apply_after` / `rule_issues` —— P4 拒得进的载荷 P5 才接受得出去，
两端不会漂移。Q115 起"无引用候选不得改动证据字段（answer/explanation/
options）"也按同一判定（`_changed_evidence_fields`）在两端复拦，且
`accept_edited` 按**最终载荷**重新判定 —— 编辑后接受不能绕过证据要求。
Q116 把题干（`content`）按**潜在事实字段**纳入同一判定；Q117-Q120 曾以
"安全变换白名单"放行宽度折叠/空白/句读装饰，第二十四轮审计 Q121 证明
字符邻居区分不了排版与**被考察字面量**（引号内的 `好。`→`好`、`a b`→
`ab`、全角 `Ａ`→`A` 都改变题目要问的对象），白名单整体移除：Q121 起
题干任何改写都是证据变更、与证据字段同等要求 citation，两处同源。
"""

from __future__ import annotations

import copy

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import Session

from app.models.ai_audit import (
    AiAuditRun,
    AiProposalBatch,
    AiProposalCitation,
    AiProposalDeletion,
    AiProposalItem,
    RISK_FLAGS,
)
from app.models.bank_source_version import BankSourceVersion
from app.models.question import Question
from app.models.question_citation import QuestionSourceCitation
from app.models.source_chunk import SourceChunk
from app.services.ai_audit import (
    PROPOSAL_KINDS,
    ToolInputError,
    _AFTER_FIELD_TYPES,
    _after_structure_issues,
    _apply_after,
    _changed_evidence_fields,
    _excerpt_issue,
    _type_label,
    base_question_hash,
    citation_relevance_issue,
    evidence_subject_text,
    formal_choice_payload,
    rule_issues,
)
from app.services.statistics_cache import invalidate_statistics_cache
from app.services.source_extract import LITERAL_HASH_ALGO, content_hash_of

__all__ = [
    "REVIEW_DECISIONS",
    "BATCH_BLOCKING_RISK_FLAGS",
    "list_runs",
    "list_batches",
    "list_proposals",
    "get_proposal",
    "list_question_citations",
    "decide_proposal",
    "batch_decide",
]

#: 单项/批量共用的决策动词。`accept_edited` 只在单项出现（批量不接受
#: 自定义载荷 —— 批量是"按 Agent 原样接受"的放大器，混入逐项编辑会让
#: 失败语义说不清）。
REVIEW_DECISIONS: tuple[str, ...] = ("accept", "accept_edited", "reject")

#: AC-AI-27 → 批量接受的红线：带风险标记的候选只能由管理员**逐项**过目
#: 后决定，批量入口一律拒绝（单项决策不受限）。
BATCH_BLOCKING_RISK_FLAGS: tuple[str, ...] = RISK_FLAGS

#: Q103 列表 kind 筛选的合法值（与暂存入口同源）。
_PROPOSAL_KINDS: tuple[str, ...] = tuple(PROPOSAL_KINDS)


@dataclass(frozen=True)
class ReviewOutcome:
    """单项决策结果（批量模式逐项返回同一形状）。"""

    item_id: int
    decision: str
    status: str  # 决策后的候选状态（accepted / rejected / conflict）
    ok: bool
    code: str | None = None  # 失败时的稳定错误码
    message: str | None = None
    applied_fields: list[str] | None = None
    citations_copied: int = 0
    citations_updated: int = 0
    #: Q111：替换整题引用集合时删除的旧行数（本次接受未使用的历史残留）。
    citations_removed: int = 0


# ---------------------------------------------------------------- 查询


def list_runs(db: Session, *, limit: int = 20, offset: int = 0) -> dict[str, Any]:
    """审核页的运行列表：run 基本信息按 pending 候选数排序（多的在前）。"""

    pending_sq = (
        select(
            AiProposalItem.run_id.label("run_id"),
            func.count(AiProposalItem.id).label("pending_count"),
        )
        .where(AiProposalItem.status == "pending")
        .group_by(AiProposalItem.run_id)
        .subquery()
    )
    total = db.execute(select(func.count(AiAuditRun.id))).scalar_one()
    rows = db.execute(
        select(AiAuditRun, func.coalesce(pending_sq.c.pending_count, 0).label("pending_count"))
        .outerjoin(pending_sq, pending_sq.c.run_id == AiAuditRun.id)
        .order_by(func.coalesce(pending_sq.c.pending_count, 0).desc(), AiAuditRun.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return {
        "total": int(total),
        "runs": [
            {
                "run_id": int(run.id),
                "bank_id": int(run.bank_id) if run.bank_id is not None else None,
                "status": run.status,
                "source_status": run.source_status,
                "snapshot_question_count": int(run.snapshot_question_count),
                "max_question_id": int(run.max_question_id),
                "is_partial": bool(run.is_partial),
                "pending_count": int(pending),
                "created_at": run.created_at.isoformat() if run.created_at else None,
            }
            for run, pending in rows
        ],
    }


#: 原文预览窗口：以摘录为中心取上下文（Q129）。
_PREVIEW_LEAD = 60
_PREVIEW_TAIL = 140
_PREVIEW_HEAD = _PREVIEW_LEAD + _PREVIEW_TAIL


def _chunk_preview(content: str | None, excerpt: str | None) -> str | None:
    """原文预览 = **以摘录为中心**的窗口；找不到摘录时退回头部截断。

    原先固定取 `content[:200]`：摘录落在 chunk 后段时，预览里根本没有被引用的
    那句话，审阅者只能靠 tooltip 猜——「摘录是否真的在原文里、上下文是否支持
    结论」这两件事就核对不了（Q129）。窗口保证摘录整体出现在预览内，
    首尾被裁掉时补 `…` 让读者知道这里不是全文开头/结尾。
    """

    if content is None:
        return None
    if not excerpt:
        return content[:_PREVIEW_HEAD]
    index = content.find(excerpt)
    if index < 0:
        # 摘录与当前 chunk 内容不一致（例如资料已重建）——不猜，退回头部预览。
        return content[:_PREVIEW_HEAD]
    start = max(0, index - _PREVIEW_LEAD)
    end = min(len(content), index + len(excerpt) + _PREVIEW_TAIL)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(content) else ""
    return f"{prefix}{content[start:end]}{suffix}"


def _citation_views(db: Session, item_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    if not item_ids:
        return {}
    rows = (
        db.execute(
            select(AiProposalCitation, SourceChunk)
            .outerjoin(SourceChunk, SourceChunk.id == AiProposalCitation.chunk_id)
            .where(AiProposalCitation.item_id.in_(item_ids))
            .order_by(AiProposalCitation.item_id, AiProposalCitation.ordinal)
        )
        .all()
    )
    out: dict[int, list[dict[str, Any]]] = {}
    for citation, chunk in rows:
        out.setdefault(int(citation.item_id), []).append(
            {
                "citation_id": int(citation.id),
                "chunk_id": int(citation.chunk_id),
                "source_version_id": int(citation.source_version_id),
                "ordinal": int(citation.ordinal),
                "excerpt": citation.excerpt,
                # 原文定位（AC-AI-29）：chunk 存在时带 locator/预览，
                # chunk 已被资料重建删掉的场合引用行仍保留（快照值）。
                "chunk_locator": chunk.locator if chunk is not None else None,
                # Q129：预览围绕摘录取窗口，不保证是全量正文。
                "chunk_preview": (
                    _chunk_preview(chunk.content, citation.excerpt)
                    if chunk is not None
                    else None
                ),
            }
        )
    return out


def _proposal_view(item: AiProposalItem, citations: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "item_id": int(item.id),
        "run_id": int(item.run_id),
        "batch_id": int(item.batch_id) if item.batch_id is not None else None,
        "bank_id": int(item.bank_id) if item.bank_id is not None else None,
        "question_id": int(item.question_id),
        "kind": item.kind,
        "status": item.status,
        "summary": item.summary,
        "evidence_type": item.evidence_type,
        "risk_flags": list(item.risk_flags or []),
        "base_question_hash": item.base_question_hash,
        "before_snapshot": item.before_snapshot,
        "after_payload": item.after_payload,
        "validation_result": item.validation_result,
        "review_comment": item.review_comment,
        "reviewed_at": item.reviewed_at.isoformat() if item.reviewed_at else None,
        "agent_idempotency_key": item.agent_idempotency_key,
        "citations": citations,
    }


def list_proposals(
    db: Session,
    *,
    run_id: int | None = None,
    status: str = "pending",
    question_id: int | None = None,
    bank_id: int | None = None,
    kind: str | None = None,
    risk_flag: str | None = None,
    batch_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """按状态列候选（默认 pending），带引用与字段 diff 所需的全部载荷。

    Q103：补齐 §11.2 要求的题库/kind/风险筛选（服务端过滤，配前端分页）。
    """

    if status not in ("pending", "accepted", "rejected", "conflict", "invalid", "all"):
        raise ToolInputError("INVALID_STATUS", f"未知的候选状态筛选：{status!r}")
    if kind is not None and kind not in _PROPOSAL_KINDS:
        raise ToolInputError("INVALID_KIND", f"未知的候选类型筛选：{kind!r}")
    if risk_flag is not None and risk_flag not in RISK_FLAGS:
        raise ToolInputError("INVALID_RISK_FLAG", f"未知的风险标记筛选：{risk_flag!r}")
    stmt = select(AiProposalItem)
    count_stmt = select(func.count(AiProposalItem.id))
    if run_id is not None:
        stmt = stmt.where(AiProposalItem.run_id == run_id)
        count_stmt = count_stmt.where(AiProposalItem.run_id == run_id)
    if question_id is not None:
        stmt = stmt.where(AiProposalItem.question_id == question_id)
        count_stmt = count_stmt.where(AiProposalItem.question_id == question_id)
    if bank_id is not None:
        stmt = stmt.where(AiProposalItem.bank_id == bank_id)
        count_stmt = count_stmt.where(AiProposalItem.bank_id == bank_id)
    if batch_id is not None:
        stmt = stmt.where(AiProposalItem.batch_id == batch_id)
        count_stmt = count_stmt.where(AiProposalItem.batch_id == batch_id)
    if kind is not None:
        stmt = stmt.where(AiProposalItem.kind == kind)
        count_stmt = count_stmt.where(AiProposalItem.kind == kind)
    if risk_flag is not None:
        # JSON 数组的跨方言包含过滤：统一 cast 成文本后按带引号的
        # 元素子串匹配（PG 的 json 类型不支持 LIKE，cast 后语义稳定）。
        needle = f'%"{risk_flag}"%'
        stmt = stmt.where(cast(AiProposalItem.risk_flags, String).like(needle))
        count_stmt = count_stmt.where(cast(AiProposalItem.risk_flags, String).like(needle))
    if status != "all":
        stmt = stmt.where(AiProposalItem.status == status)
        count_stmt = count_stmt.where(AiProposalItem.status == status)
    total = db.execute(count_stmt).scalar_one()
    items = (
        db.execute(stmt.order_by(AiProposalItem.id.desc()).offset(offset).limit(limit))
        .scalars()
        .all()
    )
    citation_map = _citation_views(db, [int(item.id) for item in items])
    return {
        "total": int(total),
        "proposals": [_proposal_view(item, citation_map.get(int(item.id), [])) for item in items],
    }


def get_proposal(db: Session, *, item_id: int) -> dict[str, Any]:
    """单项详情：字段 diff + 原文引用（AC-AI-29 的读取面）。"""

    item = db.get(AiProposalItem, item_id)
    if item is None:
        raise ToolInputError("PROPOSAL_NOT_FOUND", f"候选不存在：{item_id}")
    citations = _citation_views(db, [int(item.id)]).get(int(item.id), [])
    view = _proposal_view(item, citations)
    question = db.get(Question, int(item.question_id))
    if question is not None:
        view["question_current"] = {
            "type": question.type,
            "content": question.content,
            "options": question.options,
            "answer": question.answer,
            "explanation": question.explanation,
            "tags": list(question.tags) if question.tags else [],
            "base_question_hash": base_question_hash(question),
        }
        # 供审核页展示自动校验的细分问题（此前前端只显示候选 kind）。
        view["rule_issues"] = [
            {"code": issue.code, "field": issue.field, "message": issue.message}
            for issue in rule_issues(question)
        ]
    return view


# ---------------------------------------------------------------- 决策


def _validate_after_payload(after: dict) -> None:
    """与暂存入口同源的载荷校验：白名单 + 顶层类型 + Q85 嵌套结构。"""

    for key, value in after.items():
        expected = _AFTER_FIELD_TYPES.get(key)
        if expected is None:
            raise ToolInputError(
                "AFTER_UNKNOWN_FIELD",
                f"载荷含不可修改字段 {key!r}，允许的字段：{sorted(_AFTER_FIELD_TYPES)}",
            )
        if not isinstance(value, expected):
            raise ToolInputError(
                "AFTER_FIELD_TYPE_INVALID",
                f"载荷 {key} 的类型应为 {_type_label(expected)}，"
                f"收到 {type(value).__name__}",
            )
    for issue in _after_structure_issues(after):
        raise ToolInputError(issue["code"], str(issue["message"]))


def _apply_to_question(question: Question, after: dict) -> list[str]:
    """把载荷写进正式题目（只改出现的字段），返回被修改的字段名。

    接受前用确定性规则对"修改后形状"做一次复核（Q85 的 P5 侧）：
    应用后**新引入**的规则问题会拒绝接受；after 没修掉的原有问题
    不拦（与暂存口径一致 —— 留给人工）。

    Q136：写正式题目前再过一次正式契约（字母答案→选项原文、dict 选项→
    文本数组）。暂存侧已在提交时规范化，这里覆盖 `accept_edited` 与
    历史暂存行，确保任何接受路径落到库里的都是主系统能消费的形态。
    """

    after = formal_choice_payload(question, after)
    preexisting = {(i.code, i.field, i.message) for i in rule_issues(question)}
    applied = _apply_after(question, after)
    for issue in rule_issues(applied):
        if (issue.code, issue.field, issue.message) in preexisting:
            continue
        raise ToolInputError(
            "AFTER_RULE_VIOLATION",
            f"应用载荷后引入新问题：{issue.code}（{issue.field}）{issue.message}",
        )
    # Q152 遗留：判断题 `对/错` 与存储口径 `正确/错误` 统一，避免落库漂移。
    if getattr(question, "type", None) == "judge" and "answer" in after:
        from app.services.answers import normalize_judge
        normalized_judge = normalize_judge(after["answer"])
        if normalized_judge is not None:
            after["answer"] = normalized_judge
    # Q153：只有解析**实际改变**时才标 AI 来源，避免把未改动的人工解析错标为 AI。
    explanation_changed = (
        "explanation" in after and after["explanation"] != question.explanation
    )
    touched: list[str] = []
    for key, value in after.items():
        setattr(question, key, value)
        touched.append(key)
    if explanation_changed:
        question.explanation_origin = "ai"
    return touched


def _ensure_citations_current(
    db: Session,
    item: AiProposalItem,
    *,
    bank_id: int | None,
    snapshot_version_ids: frozenset[int],
    subject_text: str,
) -> None:
    """Q99/Q105：接受前逐条复核暂存引用仍然有效（只读，不改任何行）。

    ① chunk 仍存在且归属版本未变（资料重建会重挂/删除 chunk）；
    ② 版本仍在运行快照内（`ai_audit_runs.source_version_ids`）；
    ③ 版本与题目题库的资料绑定**当前**仍是启用状态（解绑/禁用后
       引用不再是可用证据）—— 绑定行加 `FOR UPDATE`，与并发解绑
       串行化，锁内读到的一定是决策提交前的最终状态。
    Q105：引用涉及的全部 chunk 行按 ID 稳定排序逐一 `FOR UPDATE`
    锁住后再检查——`store_chunks()` 可原地改正文或重挂版本，不锁的
    话「校验通过 → 提交」之间存在变更窗口（审计真库复现：审批停在
    校验后时另一事务改正文，审批仍成功且正式引用带旧原文）。锁住后
    任何 chunk 变更必须等本事务提交，检查结果即提交时状态；提交后
    的变更属于"引用是接受时快照"的既有语义。
    任一条不满足抛 `CITATION_STALE`。本函数必须在改题**之前**调用：
    失败时不留下任何部分写入（载荷没有碰正式题、引用没有复制）。

    Q107：`chunk_content_hash` 为 NULL 的是迁移 041 时期的旧候选 —— 无法
    证明证据未被原地改写，一律抛 `CITATION_HASH_MISSING` 拒绝接受且不
    落终态（保持 pending），走"驳回后重新提交候选"的受控流程；绝不把
    升级时的当前哈希回填成"提交时哈希"（那会把已变更内容伪装成旧证据）。
    Q123（第二十六轮审计）：快照还须带**算法身份**（`chunk_content_hash_algo`）
    —— 旧口径（宽度+空白折叠）的裸摘要在"刷新后新正文恰好等于旧正文的
    规范化结果"时与新逐字哈希同值，字符串相等本身不能证明正文未变。
    044 之前落库的行算法身份为 NULL（口径不可证明），一律抛
    `CITATION_HASH_LEGACY` 显式拒绝接受并走驳回重提；比对必须用**锁内
    从当前正文现场重算**的逐字哈希，不读 chunk 行上可能仍是历史口径的
    `content_hash`。
    Q110：摘录真实性在锁内再核一遍（旧候选的摘录早于提交侧防线落库）。
    Q125：摘录正确但与题目**明显无关**的引用同样在锁内按与提交侧共用
    的 `citation_relevance_issue` 拒绝（CITATION_IRRELEVANT）。
    """

    stored = db.execute(
        select(AiProposalCitation).where(AiProposalCitation.item_id == item.id)
    ).scalars().all()
    chunks: dict[int, SourceChunk | None] = {}
    for chunk_id in sorted({int(c.chunk_id) for c in stored}):
        chunks[chunk_id] = db.execute(
            select(SourceChunk).where(SourceChunk.id == chunk_id).with_for_update()
        ).scalar_one_or_none()
    for citation in stored:
        chunk = chunks[int(citation.chunk_id)]
        if (
            chunk is None
            or int(chunk.source_version_id) != int(citation.source_version_id)
            or int(citation.source_version_id) not in snapshot_version_ids
        ):
            raise ToolInputError(
                "CITATION_STALE",
                f"引用 chunk {citation.chunk_id} 已不在运行快照内"
                "（资料被重建或移出快照），本次接受未生效；请对照当前资料重新处置",
            )
        # Q107：041 旧候选没有提交时正文哈希 —— 不能证明证据未被改写，
        # 拒绝接受（候选保持 pending），请走驳回/重新提交的受控流程。
        if citation.chunk_content_hash is None:
            raise ToolInputError(
                "CITATION_HASH_MISSING",
                f"引用 chunk {citation.chunk_id} 是迁移前的旧候选"
                "（缺少提交时正文哈希），无法核实证据是否仍然有效；"
                "本次接受未生效，请驳回该候选并对照当前资料重新提交，"
                "或由管理员核对原文后新建候选",
            )
        # Q123：快照缺少逐字算法身份（044 之前落库，口径不可证明）——
        # 旧口径裸摘要不能证明"正文自提交以来未变"，显式拒绝接受且不落
        # 终态，走驳回重提；绝不把快照回填成当前正文哈希。
        if citation.chunk_content_hash_algo != LITERAL_HASH_ALGO:
            raise ToolInputError(
                "CITATION_HASH_LEGACY",
                f"引用 chunk {citation.chunk_id} 的提交快照来自旧哈希口径"
                "（未携带逐字算法身份），无法证明原文自提交以来逐字未变；"
                "本次接受未生效，请驳回该候选并对照当前资料重新提交",
            )
        # Q105（迁移 042）/Q123：提交快照与**锁内从当前正文现场重算**的
        # 逐字哈希比对 —— 版本没变但原文被重建原地改写即拒绝；不读 chunk
        # 行上可能仍是历史口径的 content_hash，否则未刷新的旧行会把
        # "正文未变"误报成"已改写"（反向误杀合法候选）。
        if content_hash_of(chunk.content) != citation.chunk_content_hash:
            raise ToolInputError(
                "CITATION_STALE",
                f"引用 chunk {citation.chunk_id} 的正文已被重建改写"
                "（逐字哈希不一致），本次接受未生效；请对照当前资料重新处置",
            )
        # Q110：摘录必须在 chunk 正文中逐字可核对 —— 提交侧已拦一道，
        # 审批侧在锁内对**旧候选**（防线之前落的库）再复核一次。
        issue = _excerpt_issue(chunk.content, citation.excerpt)
        if issue is not None:
            raise ToolInputError(
                issue["code"],
                f"引用 chunk {citation.chunk_id} 的{issue['message']}；"
                "本次接受未生效，请驳回该候选并对照当前资料重新提交",
            )
        # Q125：摘录逐字正确但与题目明显无关（张冠李戴）在审批侧同样
        # 拒绝 —— 与提交侧共用 `citation_relevance_issue`（两层同源），
        # 主题文本按**最终载荷**（accept 用暂存载荷、accept_edited 用
        # edited_after）构造。检查在改题/写引用之前 ⇒ 零部分写入。
        relevance = citation_relevance_issue(
            subject_text, (citation.excerpt or "", chunk.content)
        )
        if relevance is not None:
            raise ToolInputError(
                relevance["code"],
                f"引用 chunk {citation.chunk_id} 的{relevance['message']}；"
                "本次接受未生效，请驳回该候选并对照当前资料重新提交",
            )
        if bank_id is not None:
            # BankSourceVersion 是 (bank_id, source_version_id) 复合主键，
            # 没有独立 id 列 —— 用 PK 列做带锁存在性探测。
            binding = db.execute(
                select(BankSourceVersion.bank_id)
                .where(
                    BankSourceVersion.bank_id == bank_id,
                    BankSourceVersion.source_version_id == int(citation.source_version_id),
                    BankSourceVersion.is_active.is_(True),
                )
                .with_for_update()
            ).first()
            if binding is None:
                raise ToolInputError(
                    "CITATION_STALE",
                    f"引用来源版本 {citation.source_version_id} 已从题库解绑或被禁用，"
                    "本次接受未生效；请先恢复资料或重新提交候选",
                )


def _copy_citations(
    db: Session,
    item: AiProposalItem,
    *,
    question_id: int,
) -> tuple[int, int, int]:
    """暂存引用 → 正式引用（同事务；AC-AI-32 的"一致"落点）。

    有效性复核在 `_ensure_citations_current`（改题前、同一事务）；
    本函数只负责落库。返回 `(新增行数, 替换行数, 移除行数)`。

    Q111：正式引用是题目的**当前依据集合**——接受即在同一事务内替换
    整题引用集合。本次接受用不到的旧行（同题早些时候接受过的其他证据）
    被删除，否则改用不同 chunk 后新旧依据并列为"当前正式引用"，页面与
    题目内容不再一致（审计复现：第二次接受 chunk 93152 后 93151 仍在）。
    历次接受的来源追溯走审计记录（`ai_review` 决策留痕），本表只表达
    "当前题目由哪些原文块支撑"。

    Q109：同一 `(question_id, chunk_id, ordinal)` 的既有行仍**替换**
    版本与摘录 —— 再次接受同块证据后必须反映本次摘录。

    Q113：本次候选**不带引用**（格式/结构/语言类允许无 citation）时既
    不删除也不写入任何行——没有新证据就不是一次"依据替换"，原正式引用
    继续作为题目的当前依据。否则改一个标点的格式修正会把题目全部来源
    清空（第十七轮审计复现：removed=1、正式引用 1 → 0 行）。事实类候选
    在提交时强制携带 citation（`CITATION_REQUIRED_KINDS`），因此其
    incoming 必非空，仍走上方整组替换。

    Q116/Q121：无引用候选不再能改动题干（content 任何改写都要求
    citation），所以"保留原引用集合"与"题干事实未变"是同一件事——空引用
    早退不再可能把支持旧内容的来源挂到新内容上。
    """

    stored = db.execute(
        select(AiProposalCitation)
        .where(AiProposalCitation.item_id == item.id)
        .order_by(AiProposalCitation.ordinal)
    ).scalars().all()
    if not stored:
        # Q113：无引用候选 = 未主张任何新依据 → 保留原引用集合（零写入）。
        return 0, 0, 0
    #: 本次接受的引用键集合；(chunk_id, ordinal) 即唯一约束的定位键。
    incoming = {(int(c.chunk_id), int(c.ordinal)) for c in stored}
    existing_rows = db.execute(
        select(QuestionSourceCitation).where(
            QuestionSourceCitation.question_id == question_id
        )
    ).scalars().all()
    by_key = {
        (int(row.chunk_id), int(row.ordinal)): row for row in existing_rows
    }
    copied = 0
    updated = 0
    for citation in stored:
        key = (int(citation.chunk_id), int(citation.ordinal))
        existing = by_key.get(key)
        if existing is not None:
            existing.source_version_id = int(citation.source_version_id)
            existing.excerpt = citation.excerpt
            updated += 1
            continue
        db.add(
            QuestionSourceCitation(
                question_id=question_id,
                chunk_id=int(citation.chunk_id),
                source_version_id=int(citation.source_version_id),
                ordinal=int(citation.ordinal),
                excerpt=citation.excerpt,
            )
        )
        copied += 1
    removed = 0
    for row in existing_rows:
        if (int(row.chunk_id), int(row.ordinal)) not in incoming:
            db.delete(row)
            removed += 1
    return copied, updated, removed


def delete_proposal(db: Session, *, item_id: int, admin_user_id: int) -> dict[str, Any]:
    """从审核队列删除一条**待审**候选（管理员操作）。

    仅允许 pending：已审结的候选必须保留审计痕迹。物理删除条目及其引用
    （citations 外键 CASCADE），不修改题目。

    删除是审核链上的破坏性操作，必须留痕：在同一事务内先把被删候选的
    标识、内容快照与操作人写入 `ai_proposal_deletions`，再删除候选行。
    留痕 INSERT 与候选 DELETE 同属一个 `commit()`——留痕写不进去时整体
    回滚，绝不出现"删了但没记"的状态。
    """

    item = db.get(AiProposalItem, item_id)
    if item is None:
        raise ToolInputError("PROPOSAL_NOT_FOUND", f"候选不存在：{item_id}")
    if item.status != "pending":
        raise ToolInputError("PROPOSAL_NOT_PENDING", "只能删除待审候选")
    #: 引用行随候选 CASCADE 删除；删除前先固化为 JSON 快照，保住证据链。
    citations = db.execute(
        select(AiProposalCitation)
        .where(AiProposalCitation.item_id == item.id)
        .order_by(AiProposalCitation.ordinal)
    ).scalars().all()
    citation_snapshot = [
        {
            "chunk_id": int(citation.chunk_id),
            "ordinal": int(citation.ordinal),
            "source_version_id": int(citation.source_version_id),
            "chunk_content_hash": citation.chunk_content_hash,
            "chunk_content_hash_algo": citation.chunk_content_hash_algo,
            "excerpt": citation.excerpt,
        }
        for citation in citations
    ]
    deletion = AiProposalDeletion(
        item_id=int(item.id),
        run_id=int(item.run_id) if item.run_id is not None else None,
        batch_id=int(item.batch_id) if item.batch_id is not None else None,
        question_id=int(item.question_id) if item.question_id is not None else None,
        kind=item.kind,
        status=item.status,
        base_question_hash=item.base_question_hash,
        agent_idempotency_key=item.agent_idempotency_key,
        summary=item.summary,
        before_snapshot=item.before_snapshot,
        after_payload=item.after_payload,
        risk_flags=item.risk_flags,
        validation_result=item.validation_result,
        citations=citation_snapshot,
        admin_user_id=int(admin_user_id),
    )
    try:
        db.add(deletion)
        db.delete(item)
        db.commit()
    except Exception:
        # 留痕未落库时删除一并回滚：调用方看到明确失败，队列保持原状。
        db.rollback()
        raise
    return {
        "ok": True,
        "item_id": int(item_id),
        "deletion_id": int(deletion.id),
        "deleted_at": deletion.deleted_at,
    }


def decide_proposal(
    db: Session,
    *,
    item_id: int,
    admin_user_id: int,
    decision: str,
    edited_after: dict | None = None,
    review_comment: str | None = None,
    batch_mode: bool = False,
    require_run_id: int | None = None,
) -> ReviewOutcome:
    """单项决策。批量模式（`batch_mode=True`）把结构化失败折叠进返回值
    而不是抛异常 —— AC-AI-31 的"失败项不回滚其他成功项"由调用方的
    SAVEPOINT 边界保证。

    Q98：进入判定前按**固定顺序**加行锁 —— 先锁题目行（`FOR UPDATE`），
    再在锁内重读候选行，状态检查与 base hash 比对全部在锁内完成。
    并发决策同一题目时在题目行上串行化：先到者接受改题，后到者锁内
    重算哈希必然不一致 → `QUESTION_CHANGED`，不再出现双 accepted
    互相覆盖的丢失更新。批量入口的处理顺序也按题目 ID 排序（见
    `batch_decide`），保证任意两个并发事务的加锁顺序全序一致。
    """

    if decision not in REVIEW_DECISIONS:
        raise ToolInputError(
            "INVALID_DECISION", f"决策必须是 {REVIEW_DECISIONS} 之一，收到 {decision!r}"
        )
    if decision == "accept_edited" and not isinstance(edited_after, dict):
        raise ToolInputError(
            "EDITED_PAYLOAD_REQUIRED", "编辑后接受必须提供 edited_after 载荷"
        )

    item = db.get(AiProposalItem, item_id)
    if item is None:
        raise ToolInputError("PROPOSAL_NOT_FOUND", f"候选不存在：{item_id}")
    question_id = int(item.question_id)

    def fail(code: str, message: str, status: str | None = None) -> ReviewOutcome:
        """单项失败：先按需落终态（conflict/invalid），再按模式返回或抛错。

        单项模式抛 `ToolInputError`（REST 映射 409/422）；批量模式折算成
        逐项结果（AC-AI-31）—— 异常由调用方的 SAVEPOINT 边界回滚本项。
        """

        if status is not None:
            item.status = status
            item.reviewed_by = admin_user_id
            item.review_comment = message
            item.reviewed_at = datetime.now(timezone.utc)
            if not batch_mode:
                db.commit()
        if not batch_mode:
            raise ToolInputError(code, message)
        return ReviewOutcome(
            item_id=int(item.id), decision=decision, status=status or item.status,
            ok=False, code=code, message=message,
        )

    # Q98 固定锁序第一步：题目行 FOR UPDATE（SQLite 车道无锁语义，由
    # 真库车道钉住并发行为）。Q104：锁后用 populate_existing 强制刷新
    # 候选——锁前的普通 db.get 已把旧 pending 放进 identity map，不带
    # 刷新的话锁内拿到的仍是旧状态，第二会话会把已接受候选改写成 conflict。
    question = db.execute(
        select(Question).where(Question.id == question_id).with_for_update()
    ).scalar_one_or_none()
    if question is None:
        return fail("QUESTION_NOT_FOUND", "候选指向的题目已被删除", status="invalid")
    item = db.execute(
        select(AiProposalItem)
        .where(AiProposalItem.id == item_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    ).scalar_one()
    if item is None:  # 极端竞态：锁等待期间候选被物理删除
        raise ToolInputError("PROPOSAL_NOT_FOUND", f"候选不存在：{item_id}")

    if item.status != "pending":
        raise ToolInputError(
            "PROPOSAL_ALREADY_REVIEWED",
            f"候选当前状态为 {item.status!r}，只有 pending 可决策",
        )
    # Q100：批量地址里的 run ID 必须约束候选归属，跨 run 的 item 只能失败。
    if require_run_id is not None and int(item.run_id) != int(require_run_id):
        return fail(
            "RUN_ITEM_MISMATCH",
            f"候选 {item.id} 属于运行 {item.run_id}，不在运行 {require_run_id} 内",
        )
    if batch_mode and decision != "reject":
        blocking = [f for f in (item.risk_flags or []) if f in BATCH_BLOCKING_RISK_FLAGS]
        if blocking:
            return fail(
                "BATCH_RISK_FLAG_BLOCKED",
                f"候选带风险标记 {blocking}，不能批量接受；请逐项决策",
            )

    # AC-AI-30：基线哈希比对（409 冲突保护的唯一判定点，Q98 后在锁内执行）。
    current_hash = base_question_hash(question)
    if item.kind != "suspected_issue" and item.base_question_hash != current_hash:
        return fail(
            "QUESTION_CHANGED",
            "题目在 Agent 读取后被修改过（基线哈希不一致），本次决策未生效；"
            "请对照当前内容重新处置",
            status="conflict",
        )

    applied_fields: list[str] = []
    copied = 0
    updated = 0
    removed = 0
    if decision == "reject":
        item.status = "rejected"
    else:
        after = item.after_payload if decision == "accept" else edited_after
        if item.kind == "suspected_issue":
            # suspected_issue 没有修改载荷（PAYLOAD_NOT_ALLOWED 同源）：
            # "接受"只是确认该题存疑并驳回候选，不改题。
            if after:
                return fail(
                    "PAYLOAD_NOT_ALLOWED", "suspected_issue 没有正式修改载荷",
                )
            item.status = "rejected"
        else:
            if not after:
                return fail(
                    "PAYLOAD_REQUIRED", "修改类候选缺少可应用的载荷",
                )
            _validate_after_payload(after)
            # Q139：先算出**唯一一份**最终规范化载荷，后面的证据差异判定、
            # 引用主题、规则复核与实际写入全部用它 —— 此前检查看原始 after、
            # 写入看再转换后的值，字母正文乱序时会出现「检查 A、写入 C」。
            try:
                after = formal_choice_payload(question, after)
            except ToolInputError as exc:
                # 批量模式下折算为单项失败（不中断其余条目）。
                return fail(exc.code, str(exc))
            # Q115/Q116/Q121：编辑后的最终载荷重新判定同源证据 ——
            # accept_edited 不能绕过提交侧的 CITATION_REQUIRED_FOR_EVIDENCE
            # 防线，提交侧防线之前落库的旧候选也在这里补拦。无引用候选改动
            # 证据字段（answer/explanation/options 或 content 的**任何**
            # 改写）一律拒绝；检查在改题/写引用之前，失败时零部分写入
            # （批量按 SAVEPOINT 记单项失败）。
            if (
                db.execute(
                    select(AiProposalCitation.id)
                    .where(AiProposalCitation.item_id == item.id)
                    .limit(1)
                ).first()
                is None
            ):
                changed = _changed_evidence_fields(question, after)
                if changed:
                    return fail(
                        "CITATION_REQUIRED_FOR_EVIDENCE",
                        f"载荷修改了证据字段 {changed}，但该候选没有引用支撑"
                        "新内容；无引用的候选只能修改 tags，题干或其他内容"
                        "字段的改正请驳回后携带匹配新内容的 citation 重新提交。"
                        "无原文题库的 explanation 一律不可修改，纯空白修正"
                        "同样被拒",
                    )
            # Q99：引用有效性复核必须在改题**之前** —— 校验失败时零部分
            # 写入（载荷不碰正式题，会话不留脏对象，重复决策不漂移）。
            run = db.get(AiAuditRun, int(item.run_id))
            snapshot_versions = frozenset(
                int(v) for v in ((run.source_version_ids if run else None) or [])
            )
            _ensure_citations_current(
                db,
                item,
                bank_id=int(question.bank_id) if question.bank_id is not None else None,
                snapshot_version_ids=snapshot_versions,
                subject_text=evidence_subject_text(question, after),
            )
            applied_fields = _apply_to_question(question, after)
            # Q153：留痕真正应用的最终载荷（含人工编辑），供审计追溯。
            item.applied_payload = copy.deepcopy(dict(after))
            # Q111/Q113：带引用候选接受即替换整题引用集合（删掉本次未
            # 使用的旧行）；无引用候选在 _copy_citations 内早退保留原集合。
            copied, updated, removed = _copy_citations(
                db, item, question_id=int(item.question_id)
            )
            item.status = "accepted"
    item.reviewed_by = admin_user_id
    item.review_comment = review_comment
    item.reviewed_at = datetime.now(timezone.utc)
    # Q104：终态在提交**前**捕获——commit 默认 expire 属性，之后读
    # item.status 会重新 SELECT，可能与并发事务的改写竞跑。
    final_status = item.status
    if not batch_mode:
        db.commit()
        # AC-AI-32：题目内容变了，统计缓存立即失效（与 questions API 同款）。
        if applied_fields:
            invalidate_statistics_cache()
    return ReviewOutcome(
        item_id=int(item.id),
        decision=decision,
        status=final_status,
        ok=True,
        applied_fields=applied_fields,
        citations_copied=copied,
        citations_updated=updated,
        citations_removed=removed,
    )


def list_batches(db: Session, *, run_id: int) -> dict[str, Any]:
    """Q103：run 内批次列表（批次筛选下拉的数据源）。

    每批带状态、声明项数与当前 pending 数——批次选择器显示
    "批次 #id（pending n / 总 m）"用的就是这三个数。
    """

    if db.get(AiAuditRun, run_id) is None:
        raise ToolInputError("RUN_NOT_FOUND", f"运行不存在：{run_id}")
    pending_sq = (
        select(
            AiProposalItem.batch_id.label("batch_id"),
            func.count(AiProposalItem.id).label("pending_count"),
        )
        .where(AiProposalItem.status == "pending")
        .group_by(AiProposalItem.batch_id)
        .subquery()
    )
    rows = db.execute(
        select(
            AiProposalBatch,
            func.coalesce(pending_sq.c.pending_count, 0).label("pending_count"),
        )
        .outerjoin(pending_sq, pending_sq.c.batch_id == AiProposalBatch.id)
        .where(AiProposalBatch.run_id == run_id)
        .order_by(AiProposalBatch.id.desc())
    ).all()
    return {
        "run_id": int(run_id),
        "batches": [
            {
                "batch_id": int(batch.id),
                "run_id": int(batch.run_id),
                "item_count": int(batch.item_count),
                "pending_count": int(pending),
                "idempotency_key": batch.idempotency_key,
                "created_at": batch.created_at.isoformat() if batch.created_at else None,
            }
            for batch, pending in rows
        ],
    }


def list_question_citations(db: Session, *, question_id: int) -> dict[str, Any]:
    """Q102：题目正式引用的受控读取入口（AC-AI-32 的读取面）。

    只返回**正式** `question_source_citations`；候选的暂存引用仍走
    `get_proposal`（`citations` 字段），两者不混用。
    """

    if db.get(Question, question_id) is None:
        raise ToolInputError("QUESTION_NOT_FOUND", f"题目不存在：{question_id}")
    rows = (
        db.execute(
            select(QuestionSourceCitation, SourceChunk)
            .outerjoin(SourceChunk, SourceChunk.id == QuestionSourceCitation.chunk_id)
            .where(QuestionSourceCitation.question_id == question_id)
            .order_by(QuestionSourceCitation.chunk_id, QuestionSourceCitation.ordinal)
        )
        .all()
    )
    return {
        "question_id": question_id,
        "citations": [
            {
                "citation_id": int(row.id),
                "chunk_id": int(row.chunk_id),
                "source_version_id": int(row.source_version_id),
                "ordinal": int(row.ordinal),
                "excerpt": row.excerpt,
                "chunk_locator": chunk.locator if chunk is not None else None,
                # Q129：预览围绕摘录取窗口，不保证是全量正文。
                "chunk_preview": (
                    _chunk_preview(chunk.content, row.excerpt)
                    if chunk is not None
                    else None
                ),
            }
            for row, chunk in rows
        ],
    }


def batch_decide(
    db: Session,
    *,
    run_id: int,
    item_ids: list[int],
    admin_user_id: int,
    decision: str,
    review_comment: str | None = None,
) -> dict[str, Any]:
    """批量决策（AC-AI-31）：逐项 SAVEPOINT，失败项不影响成功项。"""

    if decision not in ("accept", "reject"):
        raise ToolInputError(
            "INVALID_BATCH_DECISION",
            "批量决策只支持 accept / reject（编辑后接受请逐项操作）",
        )
    if not item_ids:
        raise ToolInputError("EMPTY_BATCH", "批量决策至少需要一个候选 ID")
    if len(item_ids) > 200:
        raise ToolInputError("BATCH_TOO_LARGE", "单批最多 200 项")
    # Q106：同一候选在批内出现两次时，第一轮的成功结果会被第二轮的
    # PROPOSAL_ALREADY_REVIEWED 覆盖（结果按 ID 归并），对外全失败而
    # 库内已写入、统计缓存还不失效。入口直接拒绝重复 ID。
    int_ids = [i for i in item_ids if isinstance(i, int) or (
        isinstance(i, str) and i.strip().lstrip("-").isdigit()
    )]
    normalized = [int(i) for i in int_ids]
    if len(set(normalized)) != len(normalized):
        dupes = sorted({i for i in normalized if normalized.count(i) > 1})
        raise ToolInputError(
            "DUPLICATE_ITEM_IDS",
            f"批量候选 ID 重复：{dupes[:8]}{'…' if len(dupes) > 8 else ''}"
            "——每个候选在一批内只能出现一次",
        )
    run = db.get(AiAuditRun, run_id)
    if run is None:
        raise ToolInputError("RUN_NOT_FOUND", f"运行不存在：{run_id}")

    parsed: list[tuple[Any, int | None]] = []
    for raw_id in item_ids:
        try:
            parsed.append((raw_id, int(raw_id)))
        except (TypeError, ValueError):
            parsed.append((raw_id, None))

    # Q100：逐项校验候选归属（require_run_id），跨 run 的 item 只能失败。
    # Q98：处理顺序按题目 ID 排序 —— 两个并发批量事务即使以相反顺序
    # 提交 item_ids，加锁顺序也全序一致，不会在题目行锁上互等死锁。
    # 结果仍按入参顺序返还。
    valid_ids = [i for _, i in parsed if i is not None]
    id_question: dict[int, int] = {}
    if valid_ids:
        id_question = dict(
            db.execute(
                select(AiProposalItem.id, AiProposalItem.question_id)
                .where(AiProposalItem.id.in_(valid_ids))
            ).all()
        )
    process_order = sorted(
        (i for _, i in parsed if i is not None),
        key=lambda i: (id_question.get(i, 1 << 30), i),
    )

    results_by_id: dict[int, dict[str, Any]] = {}
    for item_id in process_order:
        # SAVEPOINT 边界：单项失败只回滚自己的事务段，绝不动外层事务
        # （AC-AI-31 的"失败项不回滚其他成功项"）。
        nested = db.begin_nested()
        try:
            outcome = decide_proposal(
                db,
                item_id=item_id,
                admin_user_id=admin_user_id,
                decision=decision,
                review_comment=review_comment,
                batch_mode=True,
                require_run_id=run_id,
            )
        except ToolInputError as exc:
            nested.rollback()
            results_by_id[item_id] = {
                "item_id": item_id, "ok": False, "code": exc.code, "message": exc.message
            }
            continue
        except Exception:
            nested.rollback()
            raise
        nested.commit()
        if outcome.ok:
            results_by_id[item_id] = {
                "item_id": outcome.item_id,
                "ok": True,
                "status": outcome.status,
                "decision": outcome.decision,
                "applied_fields": outcome.applied_fields or [],
                "citations_copied": outcome.citations_copied,
                "citations_updated": outcome.citations_updated,
                "citations_removed": outcome.citations_removed,
            }
        else:
            results_by_id[item_id] = {
                "item_id": outcome.item_id,
                "ok": False,
                "code": outcome.code,
                "message": outcome.message,
                "status": outcome.status,
            }
    results: list[dict[str, Any]] = []
    for raw_id, int_id in parsed:
        if int_id is None:
            results.append(
                {"item_id": raw_id, "ok": False, "code": "INVALID_ITEM_ID",
                 "message": f"候选 ID 不是整数：{raw_id!r}"}
            )
        else:
            results.append(results_by_id[int_id])
    accepted = sum(1 for r in results if r.get("ok"))
    db.commit()
    # AC-AI-32：批量接受了题目修改 → 统计缓存失效（全量失效，幂等）。
    if decision == "accept" and accepted:
        invalidate_statistics_cache()
    return {
        "run_id": int(run_id),
        "decision": decision,
        "accepted_count": accepted,
        "failed_count": len(results) - accepted,
        "results": results,
    }
