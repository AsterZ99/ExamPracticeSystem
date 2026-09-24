"""P4 审计运行与候选暂存的服务层（`AiMcpIntegration.md` §5.7/§5.8/§8/§9.1）。

MCP 层不得直接操作 ORM —— 本模块是审计域的 service 层，`/mcp` 只做协议
翻译。职责与不变量：

- **run 是快照**（AC-AI-26）：`start_run` 冻结题目 ID 上界、可检索版本列表
  与五态 status；之后的检索/读取/引用校验全部以快照为准。题库后来绑定
  新资料只会影响**新**运行。
- **两层校验同源**（AC-AI-24）：`_validate_item` 被 validate 工具与 submit
  流程共用，无原文时解析/事实/答案类候选在**两层**都被拒 —— 不存在
  "validate 放水、submit 再拦"或反过来的窗口。
- **确定性规则只报告不修改**（§9.1）：`rule_issues()` 给出 code/field/
  message/suggestion，绝不直接产出正式修改；一切修改都要走暂存 + 人工审核。
- **幂等靠唯一索引兜底**（AC-AI-28）：批次与条目键的重放在这里是先查后返，
  唯一约束是并发兜底 —— 两路同时提交也只会有一行落库。
- **过期是惰性的**（§5.7）：`_refresh_run` 在每次访问时把无活动超过 7 天的
  running 运行转成 expired。expired/completed/abandoned 只读保留，
  validate/submit 一律拒绝（RUN_CLOSED）。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ai_audit import (
    CITATION_REQUIRED_KINDS,
    PROPOSAL_KINDS,
    RISK_FLAGS,
    RUN_EXPIRY_DAYS,
    AiAuditRun,
    AiProposalBatch,
    AiProposalCitation,
    AiProposalItem,
)
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.services import ai_search

__all__ = [
    "ToolInputError",
    "AuditRuleIssue",
    "base_question_hash",
    "rule_issues",
    "start_run",
    "get_run",
    "get_audit_page",
    "validate_candidate",
    "submit_proposals",
    "audit_status",
    "finish_run",
]

_MAX_PAGE_SIZE = 50
_DEFAULT_PAGE_SIZE = 20
_MAX_BATCH_ITEMS = 50


class ToolInputError(ValueError):
    """工具入参/业务规则不合法。``code`` 是给 Agent 的稳定错误码。

    住在 `ai_audit`（依赖更底层的一侧），`ai_mcp_tools` 从这里引用 ——
    否则两个模块互相 import 会成环。
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def as_dict(self) -> dict[str, object]:
        return {"code": self.code, "message": self.message}


# ---------------------------------------------------------------- 基线哈希


def base_question_hash(question: Question) -> str:
    """§5.8 的题目基线哈希：规范化 JSON（排序键、无空白）后 SHA-256。

    规范化范围固定为 `type/content/options/answer/explanation/tags/bank_id`
    七个字段；`tags` 归一为排序列表，避免同样的题目因标签顺序不同而哈希漂移。
    """

    payload = {
        "type": question.type,
        "content": question.content,
        "options": question.options,
        "answer": question.answer,
        "explanation": question.explanation,
        "tags": sorted(question.tags) if question.tags else [],
        "bank_id": question.bank_id,
    }
    normalized = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- 确定性规则


@dataclass(frozen=True)
class AuditRuleIssue:
    """§9.1 的一条确定性检查结果。只报告，不修改。"""

    code: str
    field: str
    message: str
    suggestion: str | None = None

    def as_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "code": self.code,
            "field": self.field,
            "message": self.message,
        }
        if self.suggestion is not None:
            out["suggestion"] = self.suggestion
        return out


#: 判断题答案的可接受集合（现有约定）。
_JUDGE_ANSWERS = frozenset({"对", "错", "正确", "错误", "t", "f", "true", "false"})

#: 需要结构化 options 的题型。
_OPTIONS_TYPES = frozenset({"single", "multiple"})

_PUNCT = "，。；：！？、）】」》"


def _text_issues(field: str, text: str | None) -> list[AuditRuleIssue]:
    """单个文本字段的首尾空白 / 连续横向空白 / 标点异常 / 异常空行。

    围栏代码块（``` 行切换）内的内容一律不报 —— §9.1 禁止无差别折叠
    代码块、公式或有语义的换行。
    """

    issues: list[AuditRuleIssue] = []
    if text is None:
        return issues
    if text != text.strip():
        issues.append(
            AuditRuleIssue(
                code="WHITESPACE_EDGE",
                field=field,
                message="文本存在首尾空白",
                suggestion=text.strip(),
            )
        )
    spaced_lines: list[tuple[int, str]] = []
    fence = False
    for no, line in enumerate(text.splitlines() or [""], start=1):
        if line.strip().startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        if re.search(r"[^\s][ \t]{2,}[^\s]", line) or "\t" in line:
            spaced_lines.append((no, line))
        if re.search(r"[ \t]+[" + _PUNCT + r"]", line):
            issues.append(
                AuditRuleIssue(
                    code="SPACE_BEFORE_PUNCT",
                    field=f"{field}#L{no}",
                    message="标点前有异常空格",
                    suggestion=re.sub(r"[ \t]+([" + _PUNCT + r"])", r"\1", line),
                )
            )
        if re.search(r"([" + _PUNCT + r"])\1+", line):
            issues.append(
                AuditRuleIssue(
                    code="REPEATED_PUNCT",
                    field=f"{field}#L{no}",
                    message="存在重复标点",
                    suggestion=re.sub(r"([" + _PUNCT + r"])\1+", r"\1", line),
                )
            )
    for no, line in spaced_lines:
        issues.append(
            AuditRuleIssue(
                code="CONSECUTIVE_SPACES",
                field=f"{field}#L{no}",
                message="非代码文本中存在连续横向空白",
            )
        )
    if "\n\n\n" in text:
        issues.append(
            AuditRuleIssue(
                code="ABNORMAL_BLANK_LINES",
                field=field,
                message="存在连续两个以上的空行",
            )
        )
    return issues


def rule_issues(question: Question) -> list[AuditRuleIssue]:
    """§9.1 服务端确定性检查。只报告问题、建议值与字段级定位。"""

    issues: list[AuditRuleIssue] = []
    issues.extend(_text_issues("content", question.content))
    issues.extend(_text_issues("answer", question.answer))
    issues.extend(_text_issues("explanation", question.explanation))

    if not str(question.content or "").strip():
        issues.append(AuditRuleIssue("REQUIRED_EMPTY", "content", "题干为空"))
    if not str(question.answer or "").strip():
        issues.append(AuditRuleIssue("REQUIRED_EMPTY", "answer", "答案为空"))

    qtype = str(question.type or "")
    options = question.options if isinstance(question.options, dict) else None
    if qtype in _OPTIONS_TYPES:
        if not options:
            issues.append(AuditRuleIssue("OPTIONS_EMPTY", "options", "选择题缺少选项"))
        else:
            keys = [str(k) for k in options.keys()]
            for key in keys:
                if not key.strip():
                    issues.append(
                        AuditRuleIssue("OPTION_EMPTY", "options", "存在空选项键")
                    )
                value = str(options[key]) if options[key] is not None else ""
                if not value.strip():
                    issues.append(
                        AuditRuleIssue("OPTION_EMPTY", f"options.{key}", "选项内容为空")
                    )
                    continue
                issues.extend(_text_issues(f"options.{key}", value))
            if len(set(keys)) != len(keys):
                issues.append(
                    AuditRuleIssue("OPTION_DUPLICATED", "options", "选项键重复")
                )
            values = [str(options[k]) for k in keys]
            dup_values = {v for v in values if values.count(v) > 1 and v.strip()}
            if dup_values:
                issues.append(
                    AuditRuleIssue(
                        "OPTION_DUPLICATED",
                        "options",
                        f"选项内容重复：{sorted(dup_values)}",
                    )
                )
            answer = str(question.answer or "").strip()
            if qtype == "single":
                if len(answer) != 1 or (options and answer not in keys):
                    issues.append(
                        AuditRuleIssue(
                            "ANSWER_NOT_IN_OPTIONS",
                            "answer",
                            f"单选答案 {question.answer!r} 不是 options {keys} 中的单个键",
                        )
                    )
            else:  # multiple
                chars = list(answer)
                if not answer:
                    issues.append(AuditRuleIssue("ANSWER_EMPTY", "answer", "答案为空"))
                elif len(set(chars)) != len(chars):
                    issues.append(
                        AuditRuleIssue(
                            "ANSWER_DUPLICATED",
                            "answer",
                            f"多选答案有重复键：{answer!r}",
                        )
                    )
                elif options and any(c not in keys for c in chars):
                    issues.append(
                        AuditRuleIssue(
                            "ANSWER_NOT_IN_OPTIONS",
                            "answer",
                            f"答案 {answer!r} 含不属于 options {keys} 的键",
                        )
                    )
    elif options:
        issues.append(
            AuditRuleIssue(
                "TYPE_STRUCTURE_MISMATCH",
                "options",
                f"题型 {qtype!r} 不应携带结构化选项",
            )
        )
    if qtype == "judge":
        answer = str(question.answer or "").strip().lower()
        if answer and answer not in _JUDGE_ANSWERS:
            issues.append(
                AuditRuleIssue(
                    "JUDGE_ANSWER_INVALID",
                    "answer",
                    f"判断题答案 {question.answer!r} 不符合现有规范",
                )
            )
    return issues


# ---------------------------------------------------------------- 运行生命周期


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _int_field(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ToolInputError("INVALID_INPUT", f"{name} 必须是整数，收到 {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ToolInputError("INVALID_INPUT", f"{name} 必须是整数，收到 {value!r}") from exc


def _refresh_run(db: Session, run: AiAuditRun) -> AiAuditRun:
    """惰性过期（§5.7）：running 超过 7 天无活动 → expired，只读保留。"""

    if run.status != "running":
        return run
    last = run.last_activity_at
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    if _now() >= last + timedelta(days=RUN_EXPIRY_DAYS):
        run.status = "expired"
        db.commit()
    return run


def _own_run(db: Session, run_id: object, token_id: int | None) -> AiAuditRun:
    """取**属主**运行。别人的 run / 不存在的 run 对外是同一种结果
    （RUN_NOT_FOUND），不给任何探测他人 run_id 的信号。"""

    numeric = _int_field(run_id, "run_id")
    run = db.get(AiAuditRun, numeric)
    if run is None or token_id is None or run.owner_token_id != token_id:
        raise ToolInputError("RUN_NOT_FOUND", f"运行不存在：{run_id}")
    return _refresh_run(db, run)


def _run_view(run: AiAuditRun) -> dict[str, object]:
    return {
        "run_id": int(run.id),
        "bank_id": run.bank_id,
        "status": run.status,
        "source_status": run.source_status,
        "source_version_ids": list(run.source_version_ids or []),
        "capabilities": dict(run.capabilities or {}),
        "max_question_id": int(run.max_question_id),
        "page_size": int(run.page_size),
        "cursor": int(run.cursor_question_id),
        "is_partial": bool(run.is_partial),
    }


def start_run(
    db: Session,
    *,
    token_id: int,
    bank_id: object,
    page_size: object = None,
    resume_key: object = None,
) -> dict[str, object]:
    """启动一次审计运行：快照题目上界、资料版本与五态（AC-AI-26 的本体）。

    相同 `(token, resume_key)` 幂等返回原运行 —— 断点续传时 Agent 重放
    start 不会开出第二个运行。
    """

    from app.services.ai_mcp_tools import _capabilities

    bank_key = _int_field(bank_id, "bank_id")
    size = (
        _int_field(page_size, "page_size") if page_size is not None else _DEFAULT_PAGE_SIZE
    )
    if not 1 <= size <= _MAX_PAGE_SIZE:
        raise ToolInputError(
            "INVALID_PAGE_SIZE", f"page_size 必须在 1~{_MAX_PAGE_SIZE} 之间，收到 {size}"
        )
    key: str | None = None
    if resume_key is not None:
        if not isinstance(resume_key, str) or not resume_key.strip():
            raise ToolInputError("INVALID_INPUT", "resume_key 必须是非空字符串")
        key = resume_key.strip()[:64]

    if key is not None:
        existing = (
            db.query(AiAuditRun)
            .filter(AiAuditRun.owner_token_id == token_id, AiAuditRun.resume_key == key)
            .first()
        )
        if existing is not None:
            return _run_view(_refresh_run(db, existing))

    if db.get(QuestionBank, bank_key) is None:
        raise ToolInputError("BANK_NOT_FOUND", f"题库不存在：{bank_id}")

    state = ai_search.bank_source_state(db, bank_key)
    max_qid = db.scalar(select(func.max(Question.id)).where(Question.bank_id == bank_key))
    run = AiAuditRun(
        bank_id=bank_key,
        owner_token_id=token_id,
        resume_key=key,
        status="running",
        source_status=state.status,
        source_version_ids=list(state.retrievable_version_ids),
        capabilities=dict(_capabilities(state.status)),
        max_question_id=int(max_qid or 0),
        page_size=size,
    )
    db.add(run)
    try:
        db.commit()
    except Exception:
        # 并发下同一 resume key 双发：唯一索引兜底，输家回读重放（AC-AI-28）。
        db.rollback()
        if key is not None:
            replay = (
                db.query(AiAuditRun)
                .filter(
                    AiAuditRun.owner_token_id == token_id,
                    AiAuditRun.resume_key == key,
                )
                .first()
            )
            if replay is not None:
                return _run_view(_refresh_run(db, replay))
        raise
    return _run_view(run)


def get_run(db: Session, *, run_id: object, token_id: int | None) -> AiAuditRun:
    return _own_run(db, run_id, token_id)


def get_audit_page(
    db: Session,
    *,
    run_id: object,
    token_id: int | None,
    cursor: object,
    limit: object = None,
) -> dict[str, object]:
    """分页读取运行范围内的题目：内容、基线哈希与确定性 rule issues。

    只会给出 `(cursor, max_question_id]` 内的题目 —— 运行启动后录入的
    题目永远不在范围内（§5.7 的稳定分页边界，也是 run 快照的一部分）。
    """

    run = _own_run(db, run_id, token_id)
    cur = _int_field(cursor, "cursor")
    if cur < 0 or cur > run.max_question_id:
        raise ToolInputError(
            "INVALID_CURSOR", f"cursor 必须在 0~{run.max_question_id} 之间，收到 {cur}"
        )
    size = int(run.page_size)
    if limit is not None:
        requested = _int_field(limit, "limit")
        if not 1 <= requested <= size:
            raise ToolInputError(
                "INVALID_PAGE_SIZE", f"limit 必须在 1~{size} 之间，收到 {requested}"
            )
        size = requested
    rows = list(
        db.scalars(
            select(Question)
            .where(
                Question.bank_id == run.bank_id,
                Question.id <= run.max_question_id,
                Question.id > cur,
            )
            .order_by(Question.id)
            .limit(size)
        )
    )
    items = [
        {
            "question_id": int(q.id),
            "type": q.type,
            "content": q.content,
            "options": q.options,
            "answer": q.answer,
            "explanation": q.explanation,
            "base_question_hash": base_question_hash(q),
            "rule_issues": [i.as_dict() for i in rule_issues(q)],
        }
        for q in rows
    ]
    next_cursor = int(rows[-1].id) if rows else cur
    if rows:
        run.cursor_question_id = next_cursor
        run.last_activity_at = _now()
        db.commit()
    return {
        "run_id": int(run.id),
        "items": items,
        "next_cursor": next_cursor if rows else None,
        "checked_so_far": int(run.cursor_question_id),
        "max_question_id": int(run.max_question_id),
    }


def _live_counts(db: Session, run: AiAuditRun) -> dict[str, int]:
    """服务端自己统计的计数 —— 不信任 Agent 上报（§10.2 finish 的核对语义）。"""

    rows = (
        db.query(AiProposalItem.kind, AiProposalItem.risk_flags, func.count(AiProposalItem.id))
        .filter(AiProposalItem.run_id == run.id)
        .group_by(AiProposalItem.kind, AiProposalItem.risk_flags)
        .all()
    )
    candidate_count = 0
    suspected_count = 0
    insufficient_count = 0
    conflict_count = 0
    for kind, flags, count in rows:
        candidate_count += int(count)
        if kind == "suspected_issue":
            suspected_count += int(count)
        for flag in flags or []:
            if flag == "insufficient_evidence":
                insufficient_count += int(count)
            elif flag == "source_conflict":
                conflict_count += int(count)
    return {
        "checked_count": int(run.cursor_question_id),
        "candidate_count": candidate_count,
        "suspected_count": suspected_count,
        "insufficient_evidence_count": insufficient_count,
        "source_conflict_count": conflict_count,
        "explanations_skipped_source_unavailable": (
            int(run.max_question_id)
            if run.source_status != ai_search.SOURCE_READY
            else 0
        ),
    }


def audit_status(db: Session, *, run_id: object, token_id: int | None) -> dict[str, object]:
    """§10.2 get_audit_status：游标 + 服务端统计。"""

    run = _own_run(db, run_id, token_id)
    return {**_run_view(run), **_live_counts(db, run)}


def finish_run(
    db: Session,
    *,
    run_id: object,
    token_id: int | None,
    cursor: object,
    summary: object = None,
    partial: object = False,
) -> dict[str, object]:
    """收尾：未遍历到题目上界必须显式 partial，否则 AUDIT_INCOMPLETE
    （§10.2 finish_bank_audit 的核对语义，统计由服务端重算）。"""

    run = _own_run(db, run_id, token_id)
    if run.status != "running":
        raise ToolInputError("RUN_CLOSED", f"运行已结束（{run.status}），不能再收尾")
    cur = _int_field(cursor, "cursor")
    if cur < 0 or cur > run.max_question_id:
        raise ToolInputError(
            "INVALID_CURSOR", f"cursor 必须在 0~{run.max_question_id} 之间，收到 {cur}"
        )
    is_partial = bool(partial)
    if cur < run.max_question_id and not is_partial:
        raise ToolInputError(
            "AUDIT_INCOMPLETE",
            f"游标 {cur} 未遍历到题目上界 {run.max_question_id}；"
            "确要提前结束请显式传 partial=true",
        )
    run.cursor_question_id = cur
    run.status = "completed"
    run.is_partial = is_partial or cur < run.max_question_id
    run.completed_at = _now()
    run.summary = summary if isinstance(summary, dict) else None
    run.last_activity_at = _now()
    db.commit()
    return {**_run_view(run), **_live_counts(db, run)}


# ---------------------------------------------------------------- 候选校验/提交


@dataclass
class _ItemInput:
    question_id: int
    kind: str
    idempotency_key: str
    base_question_hash: str | None
    before_snapshot: dict | None
    after_payload: dict | None
    summary: str | None
    evidence_type: str | None
    risk_flags: list[str]
    citations: list[dict]


def _parse_item(raw: object, index: int | str) -> _ItemInput:
    label = f"items[{index}]"
    if not isinstance(raw, dict):
        raise ToolInputError("INVALID_INPUT", f"{label} 必须是对象")
    question_id = _int_field(raw.get("question_id"), f"{label}.question_id")
    kind = raw.get("kind")
    if kind not in PROPOSAL_KINDS:
        raise ToolInputError(
            "INVALID_KIND", f"{label}.kind 必须是 {list(PROPOSAL_KINDS)} 之一"
        )
    flags_raw = raw.get("risk_flags") or []
    if not isinstance(flags_raw, list) or any(f not in RISK_FLAGS for f in flags_raw):
        raise ToolInputError(
            "INVALID_RISK_FLAG", f"{label}.risk_flags 只能是 {list(RISK_FLAGS)} 的子集"
        )
    citations_raw = raw.get("citations") or []
    if not isinstance(citations_raw, list):
        raise ToolInputError("INVALID_INPUT", f"{label}.citations 必须是数组")
    citations: list[dict] = []
    for no, c in enumerate(citations_raw):
        if not isinstance(c, dict) or "chunk_id" not in c:
            raise ToolInputError(
                "INVALID_INPUT", f"{label}.citations[{no}] 必须是含 chunk_id 的对象"
            )
        citations.append(
            {
                "chunk_id": _int_field(c.get("chunk_id"), f"citations[{no}].chunk_id"),
                "excerpt": c.get("excerpt") if isinstance(c.get("excerpt"), str) else None,
                "ordinal": no,
            }
        )
    candidate = raw.get("candidate") if isinstance(raw.get("candidate"), dict) else {}
    base_hash = candidate.get("base_question_hash")
    if base_hash is not None and not isinstance(base_hash, str):
        raise ToolInputError(
            "INVALID_INPUT", f"{label}.candidate.base_question_hash 必须是字符串"
        )
    after = candidate.get("after")
    if after is not None and not isinstance(after, dict):
        raise ToolInputError("INVALID_INPUT", f"{label}.candidate.after 必须是对象")
    before = candidate.get("before")
    if before is not None and not isinstance(before, dict):
        raise ToolInputError("INVALID_INPUT", f"{label}.candidate.before 必须是对象")
    summary = raw.get("summary")
    if summary is not None and not isinstance(summary, str):
        raise ToolInputError("INVALID_INPUT", f"{label}.summary 必须是字符串")
    agent_key = raw.get("idempotency_key")
    if not isinstance(agent_key, str) or not agent_key.strip():
        raise ToolInputError("INVALID_INPUT", f"{label}.idempotency_key 必须是非空字符串")
    return _ItemInput(
        question_id=question_id,
        kind=str(kind),
        idempotency_key=agent_key.strip()[:64],
        base_question_hash=base_hash,
        before_snapshot=before,
        after_payload=after,
        summary=summary,
        evidence_type=raw.get("evidence_type") if isinstance(raw.get("evidence_type"), str) else None,
        risk_flags=[str(f) for f in flags_raw],
        citations=citations,
    )


def _validate_item(
    db: Session, run: AiAuditRun, item: _ItemInput
) -> tuple[list[dict], list[dict], dict, list[dict]]:
    """两层共用的候选校验。返回 (errors, warnings, normalized, rule_issues)。"""

    errors: list[dict] = []
    warnings: list[dict] = []

    def err(code: str, message: str) -> None:
        errors.append({"code": code, "message": message})

    if run.status != "running":
        err("RUN_CLOSED", f"运行已结束（{run.status}），不接受新候选")
        return errors, warnings, {}, []

    question = db.get(Question, item.question_id)
    if (
        question is None
        or question.bank_id != run.bank_id
        or question.id > run.max_question_id
    ):
        err("QUESTION_OUT_OF_RUN", f"题目 {item.question_id} 不在本次运行范围内")
        return errors, warnings, {}, []

    current_hash = base_question_hash(question)
    if item.kind == "suspected_issue":
        if item.after_payload:
            err(
                "PAYLOAD_NOT_ALLOWED",
                "suspected_issue 没有正式修改载荷，请去掉 candidate.after",
            )
    else:
        if not item.base_question_hash:
            err("BASE_HASH_REQUIRED", "修改类候选必须携带读取时的 base_question_hash")
        elif item.base_question_hash != current_hash:
            err(
                "QUESTION_CHANGED",
                "candidate.base_question_hash 与当前题目不一致，请重新读取该题",
            )
        if not item.after_payload:
            err("PAYLOAD_REQUIRED", "修改类候选必须提供 candidate.after")

    if item.kind in CITATION_REQUIRED_KINDS:
        if run.source_status != ai_search.SOURCE_READY:
            err(
                "SOURCE_UNAVAILABLE_FOR_KIND",
                f"运行资料状态为 {run.source_status!r}，{item.kind} 需要可用原文；"
                "无原文题库只能提交格式/结构/语言修复或 suspected_issue",
            )
        elif not item.citations:
            err(
                "SOURCE_CITATION_REQUIRED",
                f"{item.kind} 必须携带至少一条属于本次运行资料快照的有效 citation",
            )
    snapshot_ids = {int(v) for v in (run.source_version_ids or [])}
    for citation in item.citations:
        version_id = db.execute(
            select(SourceChunk.source_version_id).where(SourceChunk.id == citation["chunk_id"])
        ).scalar_one_or_none()
        if version_id is None or int(version_id) not in snapshot_ids:
            err(
                "CITATION_OUT_OF_SNAPSHOT",
                f"citation chunk {citation['chunk_id']} 不在本次运行的资料快照内",
            )
            break

    issues = rule_issues(question)
    normalized = {
        "question_id": item.question_id,
        "kind": item.kind,
        "base_question_hash": item.base_question_hash or current_hash,
        "current_base_question_hash": current_hash,
        "summary": item.summary,
        "risk_flags": item.risk_flags,
        "citations": item.citations,
        "needs_human_review": bool(item.risk_flags),
    }
    return errors, warnings, normalized, [i.as_dict() for i in issues]


def validate_candidate(
    db: Session,
    *,
    run_id: object,
    token_id: int | None,
    question_id: object,
    kind: object,
    candidate: object,
    citations: object,
    risk_flags: object = None,
) -> dict[str, object]:
    """单候选校验（§10.2 validate_question_candidate）。

    与 submit 共用 `_validate_item`，保证"validate 放行 ⇒ submit 收得下"
    是同一套规则，不是两份实现。
    """

    run = _own_run(db, run_id, token_id)
    item = _parse_item(
        {
            "question_id": question_id,
            "kind": kind,
            "candidate": candidate if isinstance(candidate, dict) else {},
            "citations": citations,
            "risk_flags": risk_flags,
            "idempotency_key": "validate-only",
        },
        0,
    )
    errors, warnings, normalized, rule_result = _validate_item(db, run, item)
    return {
        "errors": errors,
        "warnings": warnings,
        "risk_flags": item.risk_flags,
        "can_submit": not errors,
        "can_batch_accept": not item.risk_flags and not errors,
        "normalized": normalized,
        "rule_issues": rule_result,
    }


def submit_proposals(
    db: Session,
    *,
    run_id: object,
    token_id: int,
    idempotency_key: object,
    items: object,
) -> dict[str, object]:
    """批次提交（§10.2 submit_audit_proposals）：只写暂存区，逐项报结果。

    幂等三件套（AC-AI-28）：
    1. 批次键重放 → 原批次结果原样返回；
    2. 条目键已存在 → 该项报 duplicate（回带原 proposal ID）；
    3. 并发双发 → 唯一索引兜底，输家回读重放。
    """

    run = _own_run(db, run_id, token_id)
    if run.status != "running":
        raise ToolInputError(
            "RUN_CLOSED", f"运行已结束（{run.status}），不接受新候选"
        )
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise ToolInputError("INVALID_INPUT", "idempotency_key 必须是非空字符串")
    batch_key = idempotency_key.strip()[:64]

    replay = (
        db.query(AiProposalBatch)
        .filter(AiProposalBatch.run_id == run.id, AiProposalBatch.idempotency_key == batch_key)
        .first()
    )
    if replay is not None:
        return _batch_result(db, replay, replayed=True)

    if not isinstance(items, list) or not items:
        raise ToolInputError("INVALID_INPUT", "items 必须是非空数组")
    if len(items) > _MAX_BATCH_ITEMS:
        raise ToolInputError(
            "BATCH_TOO_LARGE", f"一次最多提交 {_MAX_BATCH_ITEMS} 项，收到 {len(items)} 项"
        )
    parsed = [_parse_item(raw, i) for i, raw in enumerate(items)]

    batch = AiProposalBatch(
        run_id=run.id,
        token_id=token_id,
        idempotency_key=batch_key,
        item_count=0,
    )
    db.add(batch)
    db.flush()

    results: list[dict[str, object]] = []
    staged = 0
    for index, item in enumerate(parsed):
        errors, _warnings, normalized, rule_result = _validate_item(db, run, item)
        if errors:
            results.append(
                {
                    "index": index,
                    "idempotency_key": item.idempotency_key,
                    "status": "rejected",
                    "errors": errors,
                }
            )
            continue
        duplicate = (
            db.query(AiProposalItem)
            .filter(
                AiProposalItem.run_id == run.id,
                AiProposalItem.agent_idempotency_key == item.idempotency_key,
            )
            .first()
        )
        if duplicate is not None:
            results.append(
                {
                    "index": index,
                    "idempotency_key": item.idempotency_key,
                    "status": "duplicate",
                    "proposal_id": int(duplicate.id),
                }
            )
            continue
        row = AiProposalItem(
            batch_id=batch.id,
            run_id=run.id,
            bank_id=run.bank_id,
            question_id=item.question_id,
            kind=item.kind,
            base_question_hash=normalized["base_question_hash"],
            before_snapshot=item.before_snapshot,
            after_payload=item.after_payload,
            summary=item.summary,
            evidence_type=item.evidence_type,
            risk_flags=item.risk_flags,
            validation_result={"rule_issues": rule_result},
            status="pending",
            agent_idempotency_key=item.idempotency_key,
        )
        db.add(row)
        db.flush()
        for citation in item.citations:
            db.add(
                AiProposalCitation(
                    item_id=row.id,
                    chunk_id=citation["chunk_id"],
                    source_version_id=_chunk_version(db, citation["chunk_id"]),
                    ordinal=citation["ordinal"],
                    excerpt=citation["excerpt"],
                )
            )
        staged += 1
        results.append(
            {
                "index": index,
                "idempotency_key": item.idempotency_key,
                "status": "staged",
                "proposal_id": int(row.id),
            }
        )

    batch.item_count = staged
    run.last_activity_at = _now()
    try:
        db.commit()
    except Exception:
        # 并发同键双发：批次唯一索引兜底，输家整体重放（AC-AI-28）。
        db.rollback()
        replay = (
            db.query(AiProposalBatch)
            .filter(
                AiProposalBatch.run_id == run.id,
                AiProposalBatch.idempotency_key == batch_key,
            )
            .first()
        )
        if replay is None:
            raise
        return _batch_result(db, replay, replayed=True)
    return _batch_result(db, batch, replayed=False, results=results)


def _chunk_version(db: Session, chunk_id: int) -> int:
    version_id = db.execute(
        select(SourceChunk.source_version_id).where(SourceChunk.id == chunk_id)
    ).scalar_one()
    return int(version_id)


def _batch_result(
    db: Session,
    batch: AiProposalBatch,
    *,
    replayed: bool,
    results: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    if results is None:
        rows = list(
            db.scalars(
                select(AiProposalItem)
                .where(AiProposalItem.batch_id == batch.id)
                .order_by(AiProposalItem.id)
            )
        )
        results = [
            {
                "index": no,
                "idempotency_key": row.agent_idempotency_key,
                "status": "staged",
                "proposal_id": int(row.id),
            }
            for no, row in enumerate(rows)
        ]
    return {
        "batch_id": int(batch.id),
        "run_id": int(batch.run_id),
        "replayed": replayed,
        "results": results,
        "staged_count": sum(1 for r in results if r["status"] == "staged"),
    }
