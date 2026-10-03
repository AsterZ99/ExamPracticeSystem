"""P4 审计运行与候选暂存的服务层（`AiMcpIntegration.md` §5.7/§5.8/§8/§9.1）。

MCP 层不得直接操作 ORM —— 本模块是审计域的 service 层，`/mcp` 只做协议
翻译。职责与不变量：

- **run 是快照**（AC-AI-26）：`start_run` 冻结题目 ID 上界、可检索版本列表
  与五态 status；之后的检索/读取/引用校验全部以快照为准。题库后来绑定
  新资料只会影响**新**运行。
- **两层校验同源**（AC-AI-24）：`_validate_item` 被 validate 工具与 submit
  流程共用，无原文时解析/事实/答案类候选在**两层**都被拒 —— 不存在
  "validate 放水、submit 再拦"或反过来的窗口。Q115/Q116 起，无引用候选
  改动证据字段（answer/explanation/options，以及**超出纯排版范围**的
  content）在提交侧被 CITATION_REQUIRED_FOR_EVIDENCE 拒绝，审批侧按
  同一判定复拦；Q117 把"纯排版"收紧为**安全变换白名单**（宽度折叠 +
  空白/句读装饰的上下文忽略），负号、上标/下标、数学式与单位字符不再
  被折叠或丢弃，语义变化一律要求引用。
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
from types import SimpleNamespace

from sqlalchemy import func, insert, literal, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.ai_audit import (
    CITATION_REQUIRED_KINDS,
    PROPOSAL_KINDS,
    RISK_FLAGS,
    RUN_EXPIRY_DAYS,
    AiAuditRun,
    AiAuditRunQuestion,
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
    """惰性过期（§5.7）：running 超过 7 天无活动 → expired，只读保留。

    Q96：过期写入用**条件 UPDATE** —— 只有行仍是「running 且活动时间
    与读到的一致」时才落 expired；并发收尾已提交 completed/expired、
    或并发取页/提交刚推进过活动时间时，WHERE 不再匹配（rowcount=0），
    刷新后按**最新状态**判断。锁外的这条路径因此不可能把并发写入的
    终态覆盖回 expired，也不会误过期刚恢复活跃的运行（READ COMMITTED
    下普通读不加锁，盲写 `status='expired'` 会按旧快照覆盖并发提交）。
    """

    if run.status != "running":
        return run
    last = run.last_activity_at
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    if _now() < last + timedelta(days=RUN_EXPIRY_DAYS):
        return run
    db.execute(
        update(AiAuditRun)
        .where(
            AiAuditRun.id == run.id,
            AiAuditRun.status == "running",
            AiAuditRun.last_activity_at == run.last_activity_at,
        )
        .values(status="expired")
    )
    db.commit()
    db.refresh(run)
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
        "confirmed_cursor": int(run.confirmed_cursor_question_id),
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
    run = AiAuditRun(
        bank_id=bank_key,
        owner_token_id=token_id,
        resume_key=key,
        status="running",
        source_status=state.status,
        source_version_ids=list(state.retrievable_version_ids),
        capabilities=dict(_capabilities(state.status)),
        # Q95：先占位，flush 后从成员表实际行数派生（见下）。
        max_question_id=0,
        snapshot_question_count=0,
        page_size=size,
    )
    db.add(run)
    try:
        db.flush()
        # Q91/Q95：用**单条** `INSERT … SELECT` 同时定上界与冻结成员 ——
        # 上界 `(SELECT max(id) …)` 与成员行在同一条语句里取得（PG 语句级
        # 快照），COUNT 与成员之间不再有可被并发移库穿插的窗口（Q95）。
        # 之后运行中移入的题目不在成员里，永远进不了旧 run（Q91）。
        db.execute(
            insert(AiAuditRunQuestion).from_select(
                ["run_id", "question_id"],
                select(
                    literal(int(run.id)).label("run_id"),
                    Question.id.label("question_id"),
                ).where(
                    Question.bank_id == bank_key,
                    Question.id
                    <= select(func.max(Question.id))
                    .where(Question.bank_id == bank_key)
                    .scalar_subquery(),
                ),
            )
        )
        # Q87/Q95：快照题目总数从**实际插入的成员行**派生（不再单独
        # COUNT 题库）—— 冻结总数恒等于成员行数，进度永不超分母；
        # 运行中删除/移库不缩分母，消失的题目由 missing_question_count
        # 单独披露。
        member_count, member_max = db.execute(
            select(
                func.count(AiAuditRunQuestion.question_id),
                func.max(AiAuditRunQuestion.question_id),
            ).where(AiAuditRunQuestion.run_id == run.id)
        ).one()
        run.snapshot_question_count = int(member_count or 0)
        run.max_question_id = int(member_max or 0)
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


def _member_question_select(run: AiAuditRun):
    """Q91：以**成员快照**为取页/计数的范围 —— `(成员表) JOIN (现存题目
    且 bank 归属未变)`。移入的低 ID 题目不在成员里（进不了旧 run），
    移出/删除的成员没有现存行（由 missing 披露），两个方向都不会漂移。"""

    return (
        select(Question)
        .join(AiAuditRunQuestion, AiAuditRunQuestion.question_id == Question.id)
        .where(
            AiAuditRunQuestion.run_id == run.id,
            Question.bank_id == run.bank_id,
            Question.id <= run.max_question_id,
        )
    )


def _member_count(db: Session, run: AiAuditRun, *, below: int | None = None, above: int | None = None) -> int:
    """成员 ∩ 现存题目（bank 归属未变）的计数，可按确认点上下界截断。"""

    stmt = _member_question_select(run).with_only_columns(func.count(Question.id))
    if below is not None:
        stmt = stmt.where(Question.id <= below)
    if above is not None:
        stmt = stmt.where(Question.id > above)
    return int(db.scalar(stmt) or 0)


def _lock_run(db: Session, run: AiAuditRun) -> None:
    """Q89/Q93/Q94：对 run 行取 `FOR UPDATE` 锁并刷新 —— 取页、收尾、
    候选提交在**同一个 run 行锁**下串行化：后到者等锁，拿到的
    status/游标已包含先到者的提交（SQLite 车道忽略 FOR UPDATE，
    行为退化为顺序执行、语义不变）。调用方锁后必须重检 run.status。"""

    db.execute(select(AiAuditRun.id).where(AiAuditRun.id == run.id).with_for_update())
    db.refresh(run)


def get_audit_page(
    db: Session,
    *,
    run_id: object,
    token_id: int | None,
    cursor: object,
    limit: object = None,
) -> dict[str, object]:
    """分页读取运行范围内的题目：内容、基线哈希与确定性 rule issues。

    只会给出 `(0, max_question_id]` 内的题目 —— 运行启动后录入的
    题目永远不在范围内（§5.7 的稳定分页边界，也是 run 快照的一部分）。

    Q82 确认制游标：进度只在**可恢复的确认点**推进。两个游标 ——
    `confirmed`（已确认边界，服务端进度）与 `delivered`（已交付边界，
    上一页可能有响应丢失）—— 客户端持有的游标必然是二者之一：

    - 传 `cursor == 上一页 next_cursor`（= delivered）：**确认**上一页
      已处理，服务端推进 confirmed 并交付下一页；
    - 传 `cursor == 已确认边界`（= confirmed，即响应丢失时手里剩的
      旧游标）：**幂等重取**已交付未确认的那一页（`redelivered=true`，
      按 `(confirmed, delivered]` 的确定性 ID 区间重放），不推进任何
      进度 —— 丢包后从旧游标重试不再跳页；
    - 其他值（倒退越过确认点、跳到未读位置）一律 `INVALID_CURSOR`，
      "把没读过的运行标成读完了"的路径仍然不存在。

    `checked_count` / `finish` 完整性都基于 confirmed，响应丢失只会
    让进度停在上一确认点，永远不会多算或漏算一页。

    Q88/Q93：取页只对 running 运行开放 —— 已结束的运行只读保留，不再
    交付题目、推进游标或刷新活动时间；状态判定在 run 行锁**之后**进行，
    等锁期间被并发收尾的运行同样被 RUN_CLOSED 拒绝。
    Q91：分页范围以启动时冻结的成员快照为准 —— 运行中移入的低 ID
    题目不在成员里，永远进不了旧 run；移出/删除的成员由 missing 披露。
    """

    run = _own_run(db, run_id, token_id)
    # Q89/Q93：先对 run 行取 `FOR UPDATE` 锁并刷新，**再**做状态判定 ——
    # 等锁期间 run 可能已被并发收尾（completed/expired），只检查锁前
    # 快照会保留"已结束运行仍交付/改写游标"的并发窗口。锁后重检 +
    # 未确认页的重取语义保证任一成功响应的 cursor 都不会失效
    # （SQLite 车道忽略 FOR UPDATE，行为退化为顺序执行，语义不变）。
    _lock_run(db, run)
    # Q88/Q93：取页只对 running 运行开放（锁后判定）—— completed/
    # expired/abandoned 只读保留，不再交付题目、推进游标或刷新活动
    # 时间；进度查询走 get_audit_status。
    if run.status != "running":
        raise ToolInputError(
            "RUN_CLOSED",
            f"运行已结束（{run.status}），不能再取页；"
            "结束的运行可通过 get_audit_status 查看进度与统计",
        )
    cur = _int_field(cursor, "cursor")
    if cur < 0 or cur > run.max_question_id:
        raise ToolInputError(
            "INVALID_CURSOR", f"cursor 必须在 0~{run.max_question_id} 之间，收到 {cur}"
        )
    confirmed = int(run.confirmed_cursor_question_id)
    delivered = int(run.cursor_question_id)
    if cur == delivered and delivered > confirmed:
        # 回传上一页 next_cursor = 确认已处理，推进确认点并交付下一页。
        confirmed = delivered
        redelivered = False
    elif cur == confirmed and delivered > confirmed:
        # 响应丢失重试：幂等重取已交付未确认的同一页，进度不动。
        redelivered = True
    elif cur == confirmed:
        redelivered = False
    else:
        raise ToolInputError(
            "INVALID_CURSOR",
            f"cursor {cur} 既不是已确认游标 {confirmed} 也不是已交付游标 "
            f"{delivered}：请回传上一页响应的 next_cursor 索取下一页；"
            "响应丢失时重传已知游标会幂等重取同一页",
        )
    size = int(run.page_size)
    if limit is not None:
        requested = _int_field(limit, "limit")
        if not 1 <= requested <= size:
            raise ToolInputError(
                "INVALID_PAGE_SIZE", f"limit 必须在 1~{size} 之间，收到 {requested}"
            )
        size = requested
    if redelivered:
        # 确定性重放：已交付的 ID 区间不变，页面内容与首调一致
        # （区间内题目此后被删除/移库的，由 Q87 的 missing 口径披露）。
        rows = list(
            db.scalars(
                _member_question_select(run)
                .where(Question.id > confirmed, Question.id <= delivered)
                .order_by(Question.id)
            )
        )
        next_cursor: int | None = delivered
        run.last_activity_at = _now()
        db.commit()
    else:
        rows = list(
            db.scalars(
                _member_question_select(run)
                .where(Question.id > confirmed)
                .order_by(Question.id)
                .limit(size)
            )
        )
        next_cursor = int(rows[-1].id) if rows else None
        delivered = int(rows[-1].id) if rows else confirmed
        run.confirmed_cursor_question_id = confirmed
        run.cursor_question_id = delivered
        run.last_activity_at = _now()
        db.commit()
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
    checked = _member_count(db, run, below=confirmed)
    return {
        "run_id": int(run.id),
        "items": items,
        "next_cursor": next_cursor,
        "checked_so_far": checked,
        "snapshot_question_count": _snapshot_question_count(run),
        "max_question_id": int(run.max_question_id),
        "confirmed_cursor": confirmed,
        "redelivered": redelivered,
    }


def _snapshot_question_count(run: AiAuditRun) -> int:
    """运行快照内的题目数 —— start 时冻结进行里的值（Q87）。

    不用 `max_question_id` 冒充题目数（ID 有空洞），也不再每次实时
    COUNT：运行中删除/移库不改写分母，消失的题目由
    `missing_question_count` 在 status/finish 里单独披露。
    """

    return int(run.snapshot_question_count or 0)


def _live_counts(
    db: Session, run: AiAuditRun, *, confirmed: int | None = None
) -> dict[str, int]:
    """服务端自己统计的计数 —— 不信任 Agent 上报（§10.2 finish 的核对语义）。

    `confirmed` 覆盖参数（Q90）：finish 在**赋值之前**用"即将确认到的
    位置"先算完整性，任何状态改动都发生在检查通过之后 —— 业务错误
    （AUDIT_INCOMPLETE）抛出时会话里不再有 run 的未提交变更。

    Q86：候选计数在 PostgreSQL 上是**单条聚合 SQL**（`count(*) FILTER` +
    `risk_flags::jsonb @>` 包含判断），不把该 run 的候选行装进应用内存
    —— 批次键没有数量上限，运行越久累计候选越多，逐行物化的内存/时延
    是无界的。SQLite（测试车道）保留有界流式循环，两条车道共用同一份
    返回形状。
    Q75：`risk_flags` 在 PostgreSQL 上是 `json` 列，没有相等比较运算符，
    聚合里先转 `jsonb` 再用包含运算符。
    Q77：`checked_count` 是已**确认**的题目数（COUNT，不是游标 ID；
    Q82 之后进度以确认点为准）。
    Q87/Q91：`snapshot_question_count` 是 start 时冻结的分母；成员以
    `ai_audit_run_questions` 快照为准 —— 移入的低 ID 题目不在成员里，
    移出/删除的成员由 `missing_question_count` 单独披露；
    `remaining_question_count` 是成员范围内尚未确认读取的现存题目数
    （finish 完整性的判据）。
    """

    candidate_count = 0
    suspected_count = 0
    insufficient_count = 0
    conflict_count = 0
    if db.get_bind().dialect.name == "postgresql":
        row = db.execute(
            text(
                "SELECT count(*) AS total,"
                " count(*) FILTER (WHERE kind = 'suspected_issue') AS suspected,"
                " count(*) FILTER (WHERE risk_flags::jsonb @> :insufficient) AS insufficient,"
                " count(*) FILTER (WHERE risk_flags::jsonb @> :conflict) AS conflict"
                " FROM ai_proposal_items WHERE run_id = :run_id"
            ),
            {
                "insufficient": '["insufficient_evidence"]',
                "conflict": '["source_conflict"]',
                "run_id": int(run.id),
            },
        ).one()
        candidate_count = int(row.total)
        suspected_count = int(row.suspected)
        insufficient_count = int(row.insufficient)
        conflict_count = int(row.conflict)
    else:
        rows = db.execute(
            select(AiProposalItem.kind, AiProposalItem.risk_flags).where(
                AiProposalItem.run_id == run.id
            )
        ).all()
        for kind, flags in rows:
            candidate_count += 1
            if kind == "suspected_issue":
                suspected_count += 1
            for flag in flags or []:
                if flag == "insufficient_evidence":
                    insufficient_count += 1
                elif flag == "source_conflict":
                    conflict_count += 1
    snapshot_total = _snapshot_question_count(run)
    confirmed_edge = (
        int(run.confirmed_cursor_question_id) if confirmed is None else int(confirmed)
    )
    existing_in_snapshot = _member_count(db, run)
    checked = _member_count(db, run, below=confirmed_edge)
    remaining = _member_count(db, run, above=confirmed_edge)
    return {
        "checked_count": checked,
        "snapshot_question_count": snapshot_total,
        "missing_question_count": max(0, snapshot_total - existing_in_snapshot),
        "remaining_question_count": remaining,
        "candidate_count": candidate_count,
        "suspected_count": suspected_count,
        "insufficient_evidence_count": insufficient_count,
        "source_conflict_count": conflict_count,
        "explanations_skipped_source_unavailable": (
            snapshot_total if run.source_status != ai_search.SOURCE_READY else 0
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
    """收尾：快照内还有未读的现存题目必须显式 partial，否则
    AUDIT_INCOMPLETE（§10.2 finish_bank_audit 的核对语义，统计由服务端重算）。

    Q77 收口的三道判定：
    1. `partial` 必须是严格布尔值 —— `bool("false")` 是 True，字符串一律拒收；
    2. cursor 必须是已确认游标或最后交付游标 —— 未读页就 `finish(cursor=上界)`
       直接 INVALID_CURSOR，"没读却标完整"从入口被堵死；
    3. 完整性判定基于服务端计数（快照内尚未确认读取的**现存**题目数），
       题目 ID 有空洞时也不会误判。

    Q82 确认制：传最后交付游标（客户端刚收到最后一页时手里持有的
    next_cursor）会在收尾时**确认**该页 —— 交付响应丢失时客户端凭
    已确认游标 finish 也成立，只是进度语义按确认点算。运行已完成时，
    同游标重试幂等返回原终态（`replayed=true`）—— finish 响应丢失后
    重试不再被 RUN_CLOSED 卡死，与批次重放同一语义。
    """

    run = _own_run(db, run_id, token_id)
    # Q93/Q94：与取页/候选提交共用同一 run 行锁 —— 等锁期间 run 可能
    # 已被并发收尾或交付，锁后刷新到的状态才是可据以写入终态的状态。
    # 重放判定（completed + 同游标）也在锁后进行，并发双 finish 只有一个
    # 真正写终态，另一个看到 completed 走重放。
    _lock_run(db, run)
    if partial is None:
        partial = False
    if not isinstance(partial, bool):
        raise ToolInputError(
            "INVALID_INPUT", f"partial 必须是布尔值，收到 {partial!r}"
        )
    cur = _int_field(cursor, "cursor")
    if run.status == "completed":
        # finish 重放（Q82）：同游标重试返回原终态；换游标仍然是 RUN_CLOSED。
        if cur == int(run.cursor_question_id) == int(run.confirmed_cursor_question_id):
            return {**_run_view(run), **_live_counts(db, run), "replayed": True}
        raise ToolInputError("RUN_CLOSED", f"运行已结束（{run.status}），不能再收尾")
    if run.status != "running":
        raise ToolInputError("RUN_CLOSED", f"运行已结束（{run.status}），不能再收尾")
    confirmed = int(run.confirmed_cursor_question_id)
    delivered = int(run.cursor_question_id)
    if cur == delivered and delivered > confirmed:
        prospective = delivered  # 终局确认最后一页
    elif cur == confirmed:
        prospective = confirmed
    else:
        raise ToolInputError(
            "INVALID_CURSOR",
            f"cursor {cur} 既不是已确认游标 {confirmed} 也不是已交付游标 "
            f"{delivered}：finish 只接受 get_audit_page 已交付/确认到的游标",
        )
    # Q90：完整性检查**先于任何状态赋值** —— counts 用"即将确认到的
    # 位置"计算，此时会话里没有任何 run 变更，AUDIT_INCOMPLETE 抛出后
    # 不会残留待提交的游标改动（MCP 层审计提交不再夹带）。
    counts = _live_counts(db, run, confirmed=prospective)
    if counts["remaining_question_count"] > 0 and not partial:
        raise ToolInputError(
            "AUDIT_INCOMPLETE",
            f"快照内还有 {counts['remaining_question_count']} 题未读"
            f"（快照共 {counts['snapshot_question_count']} 题，已确认 "
            f"{counts['checked_count']} 题，已消失 "
            f"{counts['missing_question_count']} 题）；"
            "确要提前结束请显式传 partial=true",
        )
    run.confirmed_cursor_question_id = prospective
    run.cursor_question_id = prospective  # 终态归一：不再有未确认交付
    run.is_partial = bool(partial) or counts["remaining_question_count"] > 0
    run.status = "completed"
    run.completed_at = _now()
    run.summary = summary if isinstance(summary, dict) else None
    run.last_activity_at = _now()
    db.commit()
    return {**_run_view(run), **_live_counts(db, run), "replayed": False}


# ---------------------------------------------------------------- 候选校验/提交


@dataclass
class _ItemInput:
    question_id: int
    kind: str
    idempotency_key: str
    base_question_hash: str | None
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
    # `candidate.before` 不再从客户端读取（Q79）：修改前快照由服务端从当前
    # 题目构造（见 `_validate_item`），客户端提供的值一律忽略 —— 伪造的
    # "原题"进不了暂存区，落库的 before 永远可与 base_question_hash 对账。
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
        after_payload=after,
        summary=summary,
        evidence_type=raw.get("evidence_type") if isinstance(raw.get("evidence_type"), str) else None,
        risk_flags=[str(f) for f in flags_raw],
        citations=citations,
    )


#: candidate.after 的可修改字段白名单与各自类型（Q79）。题库结构本身
#: （题型、题库归属、选项以外的键）不在 Agent 的暂存修改范围内。
_AFTER_FIELD_TYPES: dict[str, type] = {
    "content": str,
    "options": dict,
    "answer": str,
    "explanation": str,
    "tags": list,
}

#: Q115：修改这些字段就改变了题目的**事实含义** —— 候选必须携带支撑
#: 新内容的 citation 作为同源证据。标签（tags）是纯展示字段，无引用的
#: 格式/结构/语言候选仍可修改（Q113 保留的语义，由管理员 diff 复核）。
EVIDENCE_REQUIRED_FIELDS: tuple[str, ...] = ("answer", "explanation", "options")

#: Q117：安全的宽度折叠 —— **仅**全角 ASCII 变体（U+FF01–U+FF5E）折叠为
#: 对应 ASCII。不做广义 NFKC：上标/下标（`²`/`₂`）、罗马数字（`Ⅲ`）、
#: 单位连字（`℃`）等兼容分解会把有语义的字符折成普通数字/字母，属于
#: 事实变更而不是排版（第二十轮审计 Q117：`2²` 曾被折成 `22`）。
_WIDTH_FOLD = {cp: chr(cp - 0xFEE0) for cp in range(0xFF01, 0xFF5F)}

#: Q117：**总是可忽略**的句读装饰。句号的增删只是断句，不承载数学/
#: 数值语义；唯一例外见 `_typography_shape`：直接夹在两个数字之间时
#: 按数值分隔符保留（`3。14`）。
_IGNORABLE_ALWAYS = frozenset("。")

#: Q117：**仅当不紧邻 ASCII 字母/数字时可忽略**的句读标点。`n!`/`5!`
#: 是阶乘、代码 `a?b:c` 的 `?` 是运算符 —— 与 ASCII 字母/数字相邻时按
#: 符号语义保留；CJK 邻接（`什么？`/`对的！`）才是断句装饰。
_IGNORABLE_IF_SENTENCE = frozenset("！？!?")


def _ascii_alnum(char: str) -> bool:
    """单个字符是否 ASCII 字母/数字（CJK 的 `isalnum()` 为 True，不用）。"""

    return char.isascii() and char.isalnum()


def _nearest_non_space(text: str, index: int, step: int) -> str:
    """`index` 出发沿 `step` 方向最近的**非空白**字符（无则空串）。

    句读上下文按"最近的非空白邻居"判定：`n !` 里的 `!` 同样按阶乘
    保留（中间只隔空白，仍是符号用法）。
    """

    cursor = index + step
    while 0 <= cursor < len(text):
        if not text[cursor].isspace():
            return text[cursor]
        cursor += step
    return ""


def _typography_shape(text: str) -> str:
    """Q116/Q117：题干文本的**排版无关形状**（安全变换白名单）。

    只做两类变换，其余字符一律逐字保留：
    1. **宽度折叠** —— 仅全角 ASCII 变体（U+FF01–U+FF5E）→ ASCII。
       不做广义 NFKC：上标/下标（`²`/`₂`）、罗马数字（`Ⅲ`）、单位
       连字（`℃`）等兼容分解会把有语义的字符折成普通数字/字母
       （`2²` 会变成 `22`），属于事实变更而不是排版（Q117）。
    2. **忽略**空白与句读装饰，各带上下文例外：
       - 空白直接夹在两个数字之间时是数值分隔符（`1 000`），保留标记；
       - `。` 直接夹在两个数字之间同样按数值分隔符保留（`3。14`）；
       - `！？!?` 紧邻 ASCII 字母/数字时按符号语义保留（阶乘 `n!`、
         代码 `a?b:c`）；CJK 邻接（`什么？`）才是断句装饰。

    其余标点不丢弃：`-`（负号）、`.`（小数点）、`/`（分数）、`%`、
    `*`（乘号）、`,`（千分位）等承载数学/数值语义。只改宽度、空白与
    句读装饰的变换不改变该形状；改字、改数字、改运算符、增删负号/
    上标/下标都会改变它。
    """

    folded = text.translate(_WIDTH_FOLD)
    out: list[str] = []
    index = 0
    length = len(folded)
    while index < length:
        char = folded[index]
        if char.isspace():
            end = index
            while end < length and folded[end].isspace():
                end += 1
            left = _nearest_non_space(folded, index, -1)
            right = _nearest_non_space(folded, end - 1, 1)
            if left.isdigit() and right.isdigit():
                out.append(" ")  # 数字间空白 = 数值分隔符，保留标记
            index = end
            continue
        if char in _IGNORABLE_ALWAYS or char in _IGNORABLE_IF_SENTENCE:
            left = _nearest_non_space(folded, index, -1)
            right = _nearest_non_space(folded, index, 1)
            if char in _IGNORABLE_ALWAYS:
                keep = left.isdigit() and right.isdigit()
            else:
                keep = _ascii_alnum(left) or _ascii_alnum(right)
            if not keep:
                index += 1
                continue
        out.append(char)
        index += 1
    return "".join(out)


def _is_typography_only(before: str, after: str) -> bool:
    """Q116/Q117：`content` 的变化是否**只是排版**（服务端可机械判定）。

    白名单外的任何差异都要求引用：Q117 起 `-5°C` → `5°C`（负号删除）、
    `2² = 4` → `22 = 4`（上标折叠）、`0.5` → `05`、`1 000` → `1000`
    （数值分隔符）都因形状不同被拒 —— 宁可严格，题干的数值/数学语义
    不经无引用候选自动改写；放行面只剩宽度折叠、空白与句读装饰。
    """

    return _typography_shape(before) == _typography_shape(after)


def _changed_evidence_fields(question: Question, after: dict) -> list[str]:
    """Q115/Q116：载荷中**实际改变**、且必须携带同源证据的字段。

    - `answer` / `explanation` / `options`：after 值与当前题目值不等即
      变更（值相等视为未变，Q115）。
    - `content`：题干是**潜在事实字段**（Q116）——全文可能写着考点与答案
      所依据的事实，"只改格式"的候选类型标签证明不了这一点。因此只有
      服务端可判定的**纯排版变换**（Q117 安全白名单：宽度折叠、空白与
      句读装饰的上下文忽略）不算证据变更；其余题干改写与证据字段同等
      对待。

    提交侧（`_validate_item`）与审批侧（`decide_proposal` 对 accept /
    accept_edited 的最终载荷）共用本判定，两端不会漂移。
    """

    changed = [
        key
        for key in EVIDENCE_REQUIRED_FIELDS
        if key in after and getattr(question, key) != after[key]
    ]
    content = after.get("content")
    if (
        isinstance(content, str)
        and content != question.content
        and not _is_typography_only(question.content or "", content)
    ):
        changed.insert(0, "content")
    return changed


def _after_structure_issues(after: dict) -> list[dict]:
    """Q85：容器字段的**嵌套结构**校验（顶层类型之外的第二道闸）。

    顶层类型检查挡不住 `{"tags": [1, "x"]}` 或
    `{"options": {"A": {"nested": "x"}}}` —— 容器类型对但元素形状错，
    P5 直接接受会把混合类型写进正式题（`base_question_hash` 对 tags
    做 `sorted()` 也会炸）。与 `rule_issues` 的读取 schema 对齐：
    options 的键是非空字符串、值是字符串；tags 的每个元素是字符串。
    validate 与 submit 共用 `_validate_item`，这里天然两层同源。
    """

    issues: list[dict] = []
    options = after.get("options")
    if isinstance(options, dict):
        for key, value in options.items():
            if not isinstance(key, str) or not key.strip():
                issues.append(
                    {
                        "code": "AFTER_FIELD_STRUCTURE_INVALID",
                        "message": f"candidate.after.options 的选项键必须是"
                        f"非空字符串，收到 {key!r}",
                    }
                )
            elif not isinstance(value, str):
                issues.append(
                    {
                        "code": "AFTER_FIELD_STRUCTURE_INVALID",
                        "message": f"candidate.after.options.{key} 的选项值"
                        f"必须是字符串，收到 {type(value).__name__}",
                    }
                )
    tags = after.get("tags")
    if isinstance(tags, list):
        for no, tag in enumerate(tags):
            if not isinstance(tag, str):
                issues.append(
                    {
                        "code": "AFTER_FIELD_STRUCTURE_INVALID",
                        "message": f"candidate.after.tags[{no}] 的标签必须是"
                        f"字符串，收到 {type(tag).__name__}",
                    }
                )
    return issues


def _apply_after(question: Question, after: dict) -> SimpleNamespace:
    """把 `candidate.after` 应用到**原题的字段副本**上，供规则复检。

    返回的是只读替身（不落库、不影响会话里的真实 Question）——
    确定性规则跑在"修改后"的形状上，`after={"content": ""}` 这类载荷
    会在这一步被 REQUIRED_EMPTY 抓出来（Q79）。
    """

    data = {
        "type": question.type,
        "content": question.content,
        "options": question.options,
        "answer": question.answer,
        "explanation": question.explanation,
        "tags": question.tags,
    }
    data.update(after)
    return SimpleNamespace(**data)


def _excerpt_issue(content: str | None, excerpt: str | None) -> dict | None:
    """Q110：摘录真实性核实（提交与审批两层共用）。

    引用摘录必须是 chunk 正文里**逐字连续**的一段：服务端摘录裁剪器
    （`ai_search.build_excerpt`）在被截断处会加首尾 `…` 标记，核实时先
    剥掉首尾省略号与空白；核心为空、核心仍含省略号（中间被跳过）或
    核心不是正文子串时给出稳定错误码。返回 None 表示摘录可核对。
    """

    body = content or ""
    core = (excerpt or "").strip().strip("…").strip()
    if not core:
        return {
            "code": "CITATION_EXCERPT_EMPTY",
            "message": "引用缺少可核对的原文摘录（excerpt 为空）",
        }
    if "…" in core or core not in body:
        return {
            "code": "CITATION_EXCERPT_MISMATCH",
            "message": (
                "摘录与引用原文不符：必须是 chunk 正文中逐字连续的一段"
                "（仅允许首尾带省略号标记），实际正文开头为 "
                f"{body[:120]!r}"
            ),
        }
    return None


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

    server_before: dict | None = None
    if item.after_payload is not None:
        # Q79：after 白名单 + 类型检查 + 应用到原题副本后复检确定性规则。
        for key, value in item.after_payload.items():
            expected = _AFTER_FIELD_TYPES.get(key)
            if expected is None:
                err(
                    "AFTER_UNKNOWN_FIELD",
                    f"candidate.after 含不可修改字段 {key!r}，"
                    f"允许的字段：{sorted(_AFTER_FIELD_TYPES)}",
                )
            elif not isinstance(value, expected):
                err(
                    "AFTER_FIELD_TYPE_INVALID",
                    f"candidate.after.{key} 的类型应为 {expected.__name__}，"
                    f"收到 {type(value).__name__}",
                )
        # Q85：容器元素的嵌套结构（options 键/值、tags 元素类型）——
        # 顶层类型对但嵌套值错同样拒绝，嵌套载荷进不了暂存区。
        for issue in _after_structure_issues(item.after_payload):
            errors.append(issue)
        if not errors:
            applied = _apply_after(question, item.after_payload)
            preexisting = {
                (i.code, i.field, i.message) for i in rule_issues(question)
            }
            for issue in rule_issues(applied):
                if (issue.code, issue.field, issue.message) in preexisting:
                    # after 没修掉的原有问题：不拦提交，但留给人工复核。
                    warnings.append(
                        {**issue.as_dict(), "code": "AFTER_PREEXISTING_ISSUE"}
                    )
                else:
                    errors.append(
                        {
                            "code": "AFTER_RULE_VIOLATION",
                            "message": f"应用 candidate.after 后引入新问题："
                            f"{issue.code}（{issue.field}）{issue.message}",
                            "detail": issue.as_dict(),
                        }
                    )
        server_before = {
            "type": question.type,
            "content": question.content,
            "options": question.options,
            "answer": question.answer,
            "explanation": question.explanation,
            "tags": list(question.tags) if question.tags else [],
            "base_question_hash": current_hash,
        }
        # Q115/Q116/Q117：无引用候选不得改变证据字段（answer/explanation/
        # options，以及超出纯排版白名单范围的 content）——"格式修正"外壳下
        # 改答案或改题干事实会绕过引用强制：Q113 的空引用早退保留原集合，
        # 页面就把支持旧内容的来源显示成新内容的依据（第十八轮审计改答案、
        # 第十九轮审计改题干考点、第二十轮审计删负号各复现一次）。证据变更
        # 一律要求本次候选携带 citation，审批侧（含编辑后接受）按同一判定
        # 复拦。
        if item.kind != "suspected_issue" and not item.citations:
            changed = _changed_evidence_fields(question, item.after_payload)
            if changed:
                err(
                    "CITATION_REQUIRED_FOR_EVIDENCE",
                    f"candidate.after 修改了证据字段 {changed}，必须携带支撑"
                    "新内容的 citation；无引用的候选只能做不改变信息内容的"
                    "纯排版修正（宽度折叠/空白/句读装饰）或修改 tags",
                )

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
        chunk = db.execute(
            select(SourceChunk).where(SourceChunk.id == citation["chunk_id"])
        ).scalar_one_or_none()
        if chunk is None or int(chunk.source_version_id) not in snapshot_ids:
            err(
                "CITATION_OUT_OF_SNAPSHOT",
                f"citation chunk {citation['chunk_id']} 不在本次运行的资料快照内",
            )
            break
        # Q110：快照内的 chunk 逐条核实摘录可在正文中逐字核对 —— 伪造/
        # 空摘录进不了暂存区（快照外的 chunk 不泄露正文，不在此核对）。
        issue = _excerpt_issue(chunk.content, citation["excerpt"])
        if issue is not None:
            errors.append(issue)

    issues = rule_issues(question)
    normalized = {
        "question_id": item.question_id,
        "kind": item.kind,
        "base_question_hash": item.base_question_hash or current_hash,
        "current_base_question_hash": current_hash,
        "before_snapshot": server_before,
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
    # Q94：与取页/收尾共用同一 run 行锁 —— 并发下"finish 先提交、
    # submit 后获锁"时锁后重检会看到 completed，新键被 RUN_CLOSED 拒绝、
    # 已落库候选不会被关闭后新增；"submit 先提交、finish 后获锁"时
    # finish 的最终统计必然包含先落库的批次。锁后重放查询能看到并发
    # 提交者的批次，同键幂等重放在 closed 后仍然可用。
    _lock_run(db, run)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise ToolInputError("INVALID_INPUT", "idempotency_key 必须是非空字符串")
    batch_key = idempotency_key.strip()[:64]

    # 重放检查先于 RUN_CLOSED：运行收尾之后，同键重试（比如响应在网络上
    # 丢了）仍然要能拿到原批次结果 —— 这才是幂等的本意；新键提交才被
    # RUN_CLOSED 拒绝。
    replay = (
        db.query(AiProposalBatch)
        .filter(AiProposalBatch.run_id == run.id, AiProposalBatch.idempotency_key == batch_key)
        .first()
    )
    if replay is not None:
        return _batch_result(db, replay, replayed=True)

    if run.status != "running":
        raise ToolInputError(
            "RUN_CLOSED", f"运行已结束（{run.status}），不接受新候选"
        )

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
    # Q78：批次唯一约束可能在 **flush 阶段**就被并发双发触发 —— 必须在
    # 明确的冲突处理里发生，而不是留给外层兜底变成 INTERNAL_ERROR。
    try:
        db.flush()
    except IntegrityError:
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
            # Q79：before 快照由服务端构造，客户端提供的值已在解析层忽略。
            before_snapshot=normalized.get("before_snapshot"),
            after_payload=item.after_payload,
            summary=item.summary,
            evidence_type=item.evidence_type,
            risk_flags=item.risk_flags,
            validation_result={"rule_issues": rule_result},
            status="pending",
            agent_idempotency_key=item.idempotency_key,
        )
        # Q78：条目键的并发冲突同样发生在 flush 阶段。用 SAVEPOINT 隔离
        # 单条插入 —— 冲突时只回滚这一条（该条改报 duplicate，指向并发
        # 赢家的 proposal），批次的其余条目照常提交。
        nested = db.begin_nested()
        try:
            db.add(row)
            db.flush()
        except IntegrityError:
            nested.rollback()
            conflicting = (
                db.query(AiProposalItem)
                .filter(
                    AiProposalItem.run_id == run.id,
                    AiProposalItem.agent_idempotency_key == item.idempotency_key,
                )
                .first()
            )
            if conflicting is None:
                raise
            results.append(
                {
                    "index": index,
                    "idempotency_key": item.idempotency_key,
                    "status": "duplicate",
                    "proposal_id": int(conflicting.id),
                }
            )
            continue
        nested.commit()
        for citation in item.citations:
            chunk_row = db.get(SourceChunk, int(citation["chunk_id"]))
            db.add(
                AiProposalCitation(
                    item_id=row.id,
                    chunk_id=citation["chunk_id"],
                    source_version_id=_chunk_version(db, citation["chunk_id"]),
                    # Q105：记录提交时正文哈希，决策时在 chunk 行锁内比对——
                    # 重建原地改写正文（版本不变）也能被发现。
                    chunk_content_hash=(
                        chunk_row.content_hash if chunk_row is not None else None
                    ),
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
    # Q78：逐项结果（含 rejected / duplicate）持久化在批次行上 ——
    # 之后同键重放时原样返回，而不是只还原 staged 行。
    batch.item_results = results
    run.last_activity_at = _now()
    try:
        db.commit()
    except IntegrityError:
        # 防御性兜底：本事务的批次/条目都在 flush 阶段确认过唯一性，
        # commit 再撞唯一索引只剩极端竞态。回滚后按批次键重放。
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
        # Q78：重放使用**首调时持久化在批次行上的逐项结果**（含 rejected /
        # duplicate），保证"原批次结果原样返回"对任意混合批次都成立；
        # 没有存档的旧行才退回"从 staged 行推导"的旧口径。
        saved = batch.item_results or []
        if saved:
            results = [dict(entry) for entry in saved]
        else:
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
