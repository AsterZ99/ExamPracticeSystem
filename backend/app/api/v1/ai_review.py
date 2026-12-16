"""P5 管理员审核 REST API（AC-AI-29～33 的 HTTP 面）。

全部接口**仅管理员可用**（`require_admin`），错误统一为
`{detail:{code,message,context}}`。候选决策的错误码到状态码映射：

| 错误码 | HTTP |
|---|---|
| `QUESTION_CHANGED`（AC-AI-30 冲突） | 409 |
| `CITATION_STALE` / `CITATION_HASH_MISSING`（Q107 旧候选） | 409 |
| `CITATION_EXCERPT_EMPTY` / `CITATION_EXCERPT_MISMATCH`（Q110 摘录核实） | 409 |
| `PROPOSAL_NOT_FOUND` / `RUN_NOT_FOUND` | 404 |
| 其余入参/业务规则（INVALID_DECISION、AFTER_*、BATCH_*…） | 422 |

本路由**不挂 AI 功能开关**：审核的是已落库的候选数据，开关关闭时
表里不会有新候选，历史数据仍可审 —— 回滚开关不应该把待审内容锁死。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_admin
from app.services.ai_audit import ToolInputError
from app.services import ai_review

router = APIRouter(prefix="/ai-review", tags=["ai-review"])


def _error(exc: ToolInputError) -> HTTPException:
    conflict_codes = {
        "QUESTION_CHANGED",
        "CITATION_STALE",
        # Q107/Q110：证据不可信类拒绝（旧候选缺哈希、摘录核实失败）——
        # 与 CITATION_STALE 同族，语义是"当前状态不让接受"，映射 409。
        "CITATION_HASH_MISSING",
        "CITATION_EXCERPT_EMPTY",
        "CITATION_EXCERPT_MISMATCH",
    }
    not_found_codes = {"PROPOSAL_NOT_FOUND", "RUN_NOT_FOUND", "QUESTION_NOT_FOUND"}
    if exc.code in conflict_codes:
        status_code = status.HTTP_409_CONFLICT
    elif exc.code in not_found_codes:
        status_code = status.HTTP_404_NOT_FOUND
    else:
        status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    return HTTPException(
        status_code=status_code,
        detail={"code": exc.code, "message": exc.message, "context": {}},
    )


class DecisionBody(BaseModel):
    decision: str = Field(..., description="accept | accept_edited | reject")
    edited_after: dict[str, Any] | None = None
    review_comment: str | None = None


class BatchDecisionBody(BaseModel):
    item_ids: list[int] = Field(..., min_length=1)
    decision: str = Field(..., description="accept | reject")
    review_comment: str | None = None


@router.get("/runs")
def list_runs(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _admin: object = Depends(require_admin),
) -> dict:
    """运行列表（pending 候选数多的在前），审核页第一屏。"""

    return ai_review.list_runs(db, limit=limit, offset=offset)


@router.get("/batches")
def list_batches(
    run_id: int = Query(...),
    db: Session = Depends(get_db),
    _admin: object = Depends(require_admin),
) -> dict:
    """Q103：run 内批次列表（页面批次筛选下拉的数据源）。"""

    try:
        return ai_review.list_batches(db, run_id=run_id)
    except ToolInputError as exc:
        raise _error(exc) from exc


@router.get("/proposals")
def list_proposals(
    run_id: int | None = Query(None),
    status: str = Query("pending"),
    question_id: int | None = Query(None),
    bank_id: int | None = Query(None),
    kind: str | None = Query(None),
    risk_flag: str | None = Query(None),
    batch_id: int | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _admin: object = Depends(require_admin),
) -> dict:
    """候选列表（默认 pending），支持 Q103 的题库/批次/kind/风险筛选与分页。"""

    try:
        return ai_review.list_proposals(
            db, run_id=run_id, status=status, question_id=question_id,
            bank_id=bank_id, kind=kind, risk_flag=risk_flag, batch_id=batch_id,
            limit=limit, offset=offset,
        )
    except ToolInputError as exc:
        raise _error(exc) from exc


@router.get("/citations")
def list_question_citations(
    question_id: int = Query(...),
    db: Session = Depends(get_db),
    _admin: object = Depends(require_admin),
) -> dict:
    """Q102：题目正式引用的读取入口（区分于候选的暂存引用）。"""

    try:
        return ai_review.list_question_citations(db, question_id=question_id)
    except ToolInputError as exc:
        raise _error(exc) from exc


@router.get("/proposals/{item_id}")
def get_proposal(
    item_id: int,
    db: Session = Depends(get_db),
    _admin: object = Depends(require_admin),
) -> dict:
    """单项详情：before/after diff + 当前题目内容 + 结构化引用。"""

    try:
        return ai_review.get_proposal(db, item_id=item_id)
    except ToolInputError as exc:
        raise _error(exc) from exc


@router.delete("/proposals/{item_id}")
def delete_proposal(
    item_id: int,
    db: Session = Depends(get_db),
    admin: object = Depends(require_admin),
) -> dict:
    """从审核队列删除一条待审候选（管理员）。"""
    try:
        return ai_review.delete_proposal(
            db, item_id=item_id, admin_user_id=int(getattr(admin, "id"))
        )
    except ToolInputError as exc:
        raise _error(exc) from exc


@router.post("/proposals/{item_id}/decision")
def decide_proposal(
    item_id: int,
    body: DecisionBody,
    db: Session = Depends(get_db),
    admin: object = Depends(require_admin),
) -> dict:
    """单项决策：接受 / 编辑后接受 / 驳回。题目被并发修改时 409。"""

    try:
        outcome = ai_review.decide_proposal(
            db,
            item_id=item_id,
            admin_user_id=int(getattr(admin, "id")),
            decision=body.decision,
            edited_after=body.edited_after,
            review_comment=body.review_comment,
        )
    except ToolInputError as exc:
        raise _error(exc) from exc
    return {
        "item_id": outcome.item_id,
        "decision": outcome.decision,
        "status": outcome.status,
        "ok": outcome.ok,
        "applied_fields": outcome.applied_fields or [],
        "citations_copied": outcome.citations_copied,
        "citations_updated": outcome.citations_updated,
        "citations_removed": outcome.citations_removed,
        "code": outcome.code,
        "message": outcome.message,
    }


@router.post("/runs/{run_id}/batch-decision")
def batch_decide(
    run_id: int,
    body: BatchDecisionBody,
    db: Session = Depends(get_db),
    admin: object = Depends(require_admin),
) -> dict:
    """批量决策：逐项 SAVEPOINT，失败项不回滚成功项（AC-AI-31）。"""

    try:
        return ai_review.batch_decide(
            db,
            run_id=run_id,
            item_ids=body.item_ids,
            admin_user_id=int(getattr(admin, "id")),
            decision=body.decision,
            review_comment=body.review_comment,
        )
    except ToolInputError as exc:
        raise _error(exc) from exc
