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
两端不会漂移。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ai_audit import (
    AiAuditRun,
    AiProposalCitation,
    AiProposalItem,
    RISK_FLAGS,
)
from app.models.question import Question
from app.models.question_citation import QuestionSourceCitation
from app.models.source_chunk import SourceChunk
from app.services.ai_audit import (
    ToolInputError,
    _AFTER_FIELD_TYPES,
    _after_structure_issues,
    _apply_after,
    base_question_hash,
    rule_issues,
)
from app.services.statistics_cache import invalidate_statistics_cache

__all__ = [
    "REVIEW_DECISIONS",
    "BATCH_BLOCKING_RISK_FLAGS",
    "list_runs",
    "list_proposals",
    "get_proposal",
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
                "chunk_preview": chunk.content[:200] if chunk is not None else None,
            }
        )
    return out


def _proposal_view(item: AiProposalItem, citations: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "item_id": int(item.id),
        "run_id": int(item.run_id),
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
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """按状态列候选（默认 pending），带引用与字段 diff 所需的全部载荷。"""

    if status not in ("pending", "accepted", "rejected", "conflict", "invalid", "all"):
        raise ToolInputError("INVALID_STATUS", f"未知的候选状态筛选：{status!r}")
    stmt = select(AiProposalItem)
    count_stmt = select(func.count(AiProposalItem.id))
    if run_id is not None:
        stmt = stmt.where(AiProposalItem.run_id == run_id)
        count_stmt = count_stmt.where(AiProposalItem.run_id == run_id)
    if question_id is not None:
        stmt = stmt.where(AiProposalItem.question_id == question_id)
        count_stmt = count_stmt.where(AiProposalItem.question_id == question_id)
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
                f"载荷 {key} 的类型应为 {expected.__name__}，收到 {type(value).__name__}",
            )
    for issue in _after_structure_issues(after):
        raise ToolInputError(issue["code"], str(issue["message"]))


def _apply_to_question(question: Question, after: dict) -> list[str]:
    """把载荷写进正式题目（只改出现的字段），返回被修改的字段名。

    接受前用确定性规则对"修改后形状"做一次复核（Q85 的 P5 侧）：
    应用后**新引入**的规则问题会拒绝接受；after 没修掉的原有问题
    不拦（与暂存口径一致 —— 留给人工）。
    """

    preexisting = {(i.code, i.field, i.message) for i in rule_issues(question)}
    applied = _apply_after(question, after)
    for issue in rule_issues(applied):
        if (issue.code, issue.field, issue.message) in preexisting:
            continue
        raise ToolInputError(
            "AFTER_RULE_VIOLATION",
            f"应用载荷后引入新问题：{issue.code}（{issue.field}）{issue.message}",
        )
    touched: list[str] = []
    for key, value in after.items():
        setattr(question, key, value)
        touched.append(key)
    return touched


def _copy_citations(db: Session, item: AiProposalItem, question_id: int) -> int:
    """暂存引用 → 正式引用（同事务；AC-AI-32 的"一致"落点）。

    `(question_id, chunk_id, ordinal)` 唯一兜底：重复证据的多份候选被
    先后接受时不堆重复行（应用层按既有行保留）。
    """

    stored = db.execute(
        select(AiProposalCitation)
        .where(AiProposalCitation.item_id == item.id)
        .order_by(AiProposalCitation.ordinal)
    ).scalars().all()
    copied = 0
    for citation in stored:
        exists = db.execute(
            select(QuestionSourceCitation.id).where(
                QuestionSourceCitation.question_id == question_id,
                QuestionSourceCitation.chunk_id == citation.chunk_id,
                QuestionSourceCitation.ordinal == citation.ordinal,
            )
        ).first()
        if exists is not None:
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
    return copied


def decide_proposal(
    db: Session,
    *,
    item_id: int,
    admin_user_id: int,
    decision: str,
    edited_after: dict | None = None,
    review_comment: str | None = None,
    batch_mode: bool = False,
) -> ReviewOutcome:
    """单项决策。批量模式（`batch_mode=True`）把结构化失败折叠进返回值
    而不是抛异常 —— AC-AI-31 的"失败项不回滚其他成功项"由调用方的
    SAVEPOINT 边界保证。"""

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

    if item.status != "pending":
        raise ToolInputError(
            "PROPOSAL_ALREADY_REVIEWED",
            f"候选当前状态为 {item.status!r}，只有 pending 可决策",
        )
    if batch_mode and decision != "reject":
        blocking = [f for f in (item.risk_flags or []) if f in BATCH_BLOCKING_RISK_FLAGS]
        if blocking:
            return fail(
                "BATCH_RISK_FLAG_BLOCKED",
                f"候选带风险标记 {blocking}，不能批量接受；请逐项决策",
            )

    question = db.get(Question, int(item.question_id))
    if question is None:
        return fail("QUESTION_NOT_FOUND", "候选指向的题目已被删除", status="invalid")

    # AC-AI-30：基线哈希比对（409 冲突保护的唯一判定点）。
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
            applied_fields = _apply_to_question(question, after)
            copied = _copy_citations(db, item, int(item.question_id))
            item.status = "accepted"
    item.reviewed_by = admin_user_id
    item.review_comment = review_comment
    item.reviewed_at = datetime.now(timezone.utc)
    if not batch_mode:
        db.commit()
        # AC-AI-32：题目内容变了，统计缓存立即失效（与 questions API 同款）。
        if applied_fields:
            invalidate_statistics_cache()
    return ReviewOutcome(
        item_id=int(item.id),
        decision=decision,
        status=item.status,
        ok=True,
        applied_fields=applied_fields,
        citations_copied=copied,
    )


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
    run = db.get(AiAuditRun, run_id)
    if run is None:
        raise ToolInputError("RUN_NOT_FOUND", f"运行不存在：{run_id}")

    results: list[dict[str, Any]] = []
    for raw_id in item_ids:
        try:
            item_id = int(raw_id)
        except (TypeError, ValueError):
            results.append(
                {"item_id": raw_id, "ok": False, "code": "INVALID_ITEM_ID",
                 "message": f"候选 ID 不是整数：{raw_id!r}"}
            )
            continue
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
            )
        except ToolInputError as exc:
            nested.rollback()
            results.append(
                {"item_id": item_id, "ok": False, "code": exc.code, "message": exc.message}
            )
            continue
        except Exception:
            nested.rollback()
            raise
        nested.commit()
        if outcome.ok:
            results.append(
                {
                    "item_id": outcome.item_id,
                    "ok": True,
                    "status": outcome.status,
                    "decision": outcome.decision,
                    "applied_fields": outcome.applied_fields or [],
                    "citations_copied": outcome.citations_copied,
                }
            )
        else:
            results.append(
                {
                    "item_id": outcome.item_id,
                    "ok": False,
                    "code": outcome.code,
                    "message": outcome.message,
                    "status": outcome.status,
                }
            )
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
