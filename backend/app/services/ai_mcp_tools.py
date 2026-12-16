"""MCP 工具的业务实现（`AiMcpIntegration.md` §10.2 P3 只读面 + P4 审计运行）。

§10.1 的硬规矩：**MCP 层不得直接操作 ORM** —— 本模块就是那个「service 层」，
`/mcp` 端点只做协议翻译，所有数据访问都走这里。

P3 四个只读工具：

- `resolve_bank`：重名返回 ``ambiguous``，绝不自动选择（AC-AI-16）；
- `get_bank_ai_context`：§8.1 的上下文结构 + §8.2 能力矩阵；
- `search_bank_sources` / `read_source_chunks`：**P4 起收紧为 run 快照**
  （§10.2 注记：「边界只会更紧不会更松」）—— 输入从 `bank_id` 换成
  `run_id`，可访问范围 = 运行启动时冻结的资料版本列表（AC-AI-26）。
  运行启动后新绑定/停用的资料都不改变本次运行的范围；停用后**新开**
  的运行快照为空，读取自然被拒 —— "停用必须立刻挡住新访问"的性质由
  新运行承接。

P4 审计运行工具（`start_bank_audit` / `get_audit_page` /
`validate_question_candidate` / `submit_audit_proposals` / `get_audit_status`
/ `finish_bank_audit`）：全部委托 `ai_audit` 服务层；**只写暂存区**
（`ai_proposal_*`），正式题目写入/删除/审批仍然不存在（AC-AI-17 的
P4 收窄口径：暂存候选可以有，正式写题永远没有）。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.services import ai_audit, ai_search
from app.services.ai_audit import ToolInputError
from app.services.ai_embedding import EmbeddingError

__all__ = [
    "TOOL_NAMES",
    "ToolInputError",
    "resolve_bank",
    "get_bank_ai_context",
    "search_bank_sources_tool",
    "read_source_chunks",
]

#: 工具白名单（AC-AI-17）。`/mcp` 的 tools/list 与 tools/call 都以它为准 ——
#: 白名单之外的名字根本不存在。P4 新增六个审计运行工具，全部只写暂存区。
TOOL_NAMES: tuple[str, ...] = (
    "resolve_bank",
    "get_bank_ai_context",
    "search_bank_sources",
    "read_source_chunks",
    "start_bank_audit",
    "get_audit_page",
    "validate_question_candidate",
    "submit_audit_proposals",
    "get_audit_status",
    "finish_bank_audit",
    "withdraw_audit_proposal",
)

_READ_CHUNKS_MAX = 20


def _int_arg(value: object, *, field: str) -> int:
    """把入参统一转成整数；失败翻成 `ToolInputError`（Q63/RA-AI-05）。

    裸 `int(value)` 对缺失/非数字值抛 `TypeError`/`ValueError`，会穿透
    `_call_tool` 的 `ToolInputError` 捕获变成 HTTP 500 且不留审计。
    畸形输入对 Agent 就该是结构化的 `INVALID_INPUT`，不是 500。
    """

    if isinstance(value, bool) or not isinstance(value, (int, str)):
        # bool 是 int 的子类：`true` 当 bank_id 用是畸形输入，不是 1。
        raise ToolInputError("INVALID_INPUT", f"{field} 必须是整数，收到 {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ToolInputError(
            "INVALID_INPUT", f"{field} 必须是整数，收到 {value!r}"
        ) from exc


# --------------------------------------------------------------------- resolve_bank


@dataclass(frozen=True)
class BankRef:
    bank_id: int
    name: str
    question_count: int

    def as_dict(self) -> dict[str, object]:
        return {
            "bank_id": self.bank_id,
            "name": self.name,
            "question_count": self.question_count,
        }


def _bank_ref(db: Session, bank: QuestionBank) -> BankRef:
    count = (
        db.query(func.count(Question.id)).filter(Question.bank_id == bank.id).scalar()
    )
    return BankRef(bank_id=int(bank.id), name=str(bank.name), question_count=int(count or 0))


def resolve_bank(db: Session, name_or_id: object) -> dict[str, object]:
    """按 ID 或名称找题库。重名 → ``ambiguous`` + 候选列表（AC-AI-16）。

    Agent 拿到 ``ambiguous`` 必须让用户选择；这里不替它猜，连"精确匹配唯一
    就直接选"这类贴心都不做 —— 规格里写的是「唯一题库或候选列表」，
    语义由 status 单一字段承载，避免调用方解析两套结构。
    """

    text = str(name_or_id).strip() if name_or_id is not None else ""
    if not text:
        raise ToolInputError("INVALID_INPUT", "name_or_id 不能为空")
    if text.isdigit():
        bank = db.get(QuestionBank, int(text))
        if bank is None:
            return {"status": "not_found", "banks": []}
        return {"status": "unique", "banks": [_bank_ref(db, bank).as_dict()]}
    matches = list(db.scalars(select(QuestionBank).where(QuestionBank.name == text)))
    if not matches:
        return {"status": "not_found", "banks": []}
    refs = [_bank_ref(db, bank).as_dict() for bank in matches]
    if len(matches) > 1:
        return {"status": "ambiguous", "banks": refs}
    return {"status": "unique", "banks": refs}


# ----------------------------------------------------------------- get_bank_ai_context


def _capabilities(status: str) -> dict[str, bool]:
    """§8.2 能力矩阵。原文不可用的四种状态下，事实类能力一律关闭。"""

    ready = status == ai_search.SOURCE_READY
    return {
        "rule_audit": True,
        "language_audit": True,
        "factual_audit": ready,
        "generate_explanation": ready,
        "revise_explanation": ready,
    }


_STATUS_MESSAGES = {
    ai_search.SOURCE_NONE: "该题库未绑定原文资料，可以执行格式和结构检查，"
    "但不能生成原文解析。",
    ai_search.SOURCE_PROCESSING: "已绑定资料尚在抽取或索引中，暂不能基于原文检索；"
    "格式和结构检查不受影响。",
    ai_search.SOURCE_READY: "该题库已绑定可检索的原文资料。",
    ai_search.SOURCE_FAILED: "该题库绑定的资料均处理失败，暂不能基于原文检索；"
    "格式和结构检查不受影响。请在管理端查看失败原因并重试。",
    ai_search.SOURCE_STALE: "资料或 Embedding 模型已变化，索引等待重建；"
    "检索结果可能不完整，格式和结构检查不受影响。",
}


def get_bank_ai_context(db: Session, bank_id: object) -> dict[str, object]:
    """§8.1 的题库 AI 上下文。五态由 `ai_search.bank_source_state` 判定。"""

    bank_key = _int_arg(bank_id, field="bank_id")
    bank = db.get(QuestionBank, bank_key)
    if bank is None:
        raise ToolInputError("BANK_NOT_FOUND", f"题库不存在：{bank_id}")
    state = ai_search.bank_source_state(db, bank_key)
    return {
        **state.as_dict(),
        "bank_name": str(bank.name),
        "capabilities": _capabilities(state.status),
        "message": _STATUS_MESSAGES.get(state.status, state.message),
    }


# ------------------------------------------------------------------ search_bank_sources


def search_bank_sources_tool(
    db: Session,
    *,
    run_id: object,
    token_id: int | None,
    query: object,
    mode: object = ai_search.MODE_HYBRID,
    top_k: object = ai_search.DEFAULT_LIMIT,
) -> dict[str, object]:
    """检索工具（P4 起 run 快照限定，Q76 收口）。

    可检索范围 = 运行启动时冻结的资料版本列表（AC-AI-26），且在**候选检索与
    排名之前**生效 —— `snapshot_strict=True` 让 `ai_search` 只在快照版本内出候选，
    运行启动后新绑定的资料即使得分再高也不占 top_k 名额；不存在"排进前 k
    再被过滤掉"的窗口。快照即范围、不回查实时绑定：旧资料在运行启动后被停用，
    本次运行照常可检索/可读取（新开运行的快照为空，自然不可访问）——
    search 与 read_source_chunks 对停用资料语义一致（Q76）。
    快照为空（无资料/处理中/失败/未就绪时启动）直接返回结构化 unavailable，
    绝不用空结果冒充"没有证据"（§8.3）。
    """

    if not isinstance(query, str) or not query.strip():
        raise ToolInputError("INVALID_QUERY", "query 不能为空")
    if not ai_search.query_terms(query):
        # 纯标点查询会让 like 变成 `%%` 全表匹配 —— 在工具层就拒绝。
        raise ToolInputError("INVALID_QUERY", "query 里没有任何可用的检索词")
    if mode is not None and not isinstance(mode, str):
        raise ToolInputError("INVALID_INPUT", f"mode 必须是字符串，收到 {mode!r}")
    requested_mode = str(mode) if mode is not None else ai_search.MODE_HYBRID
    if requested_mode not in ai_search.MODES:
        raise ToolInputError(
            "INVALID_INPUT",
            f"mode 只能是 {list(ai_search.MODES)} 之一，收到 {requested_mode!r}",
        )
    top_k_value = _int_arg(top_k, field="top_k") if top_k is not None else None
    run = ai_audit.get_run(db, run_id=run_id, token_id=token_id)
    snapshot = {int(v) for v in (run.source_version_ids or [])}

    def unavailable_payload(unavailable: dict[str, object]) -> dict[str, object]:
        """Q133：检索失败也返回与成功**同一套信封**。

        此前 unavailable 分支只有 `{unavailable, results, degraded}`，缺
        `bank_id`/`mode`/`requested_mode`/`degraded_reason`/`source_status`，
        按统一结构解析的客户端会取不到字段。`unavailable` 现在只作附加字段。
        """

        return {
            "bank_id": int(run.bank_id),
            "mode": requested_mode,
            "requested_mode": requested_mode,
            "degraded": True,
            "degraded_reason": unavailable.get("code"),
            "source_status": run.source_status,
            "embedding_ms": 0.0,
            "search_ms": 0.0,
            "total_ms": 0.0,
            "results": [],
            "unavailable": unavailable,
        }

    if not snapshot:
        return unavailable_payload({
            "code": ai_search.BANK_SOURCE_NOT_CONFIGURED,
            "message": f"本次运行启动时无可检索资料（状态 {run.source_status!r}）",
            "status": run.source_status,
            "context": {"run_id": int(run.id), "bank_id": run.bank_id},
        })
    try:
        outcome = ai_search.search_bank_sources(
            db,
            bank_id=int(run.bank_id),
            query=query,
            mode=requested_mode,
            limit=top_k_value if top_k_value is not None else ai_search.DEFAULT_LIMIT,
            snapshot_version_ids=sorted(snapshot),
            snapshot_strict=True,
        )
    except ai_search.SourceUnavailable as exc:
        # 运行启动后有资料、但当前绑定整体不可用：同样结构化上报。
        return unavailable_payload(exc.as_dict())
    except EmbeddingError as exc:
        # 语义腿的 embedding 服务本身不可用（关闸/未配置/超时…）：
        # semantic 模式走到这里说明服务层判定不能降级，如实上报。
        return unavailable_payload({
            "code": exc.code,
            "message": str(exc),
            "status": ai_search.SOURCE_READY,
            "context": exc.context or {},
        })
    payload = outcome.as_dict()
    # 快照语义：响应里的资料状态以运行启动时的五态为准，不回显实时绑定状态。
    payload["source_status"] = run.source_status
    return payload


# -------------------------------------------------------------------- read_source_chunks


def read_source_chunks(
    db: Session, *, run_id: object, token_id: int | None, chunk_ids: object
) -> dict[str, object]:
    """按 ID 读原文块（P4 起 run 快照限定）。硬边界（AC-AI-18/26）：

    1. 一次最多 20 条（§10.2）；
    2. 可读范围 = **运行启动时冻结的版本列表** —— 运行启动后资料被停用
       不影响本次运行（快照语义，AC-AI-26），但停用后新开的运行快照为空，
       读取自然被拒；
    3. 越界（不属于快照）、已停用、未就绪、不存在的 ID **对外是同一种结果**：
       逐条报 ``out_of_scope``，不给任何探测他人 chunk_id 的信号；
    4. 没有"按页码/路径随便读"的入口。
    """

    if not isinstance(chunk_ids, (list, tuple)) or not chunk_ids:
        raise ToolInputError("INVALID_INPUT", "chunk_ids 必须是非空数组")
    if len(chunk_ids) > _READ_CHUNKS_MAX:
        raise ToolInputError(
            "CHUNK_BATCH_TOO_LARGE",
            f"一次最多读 {_READ_CHUNKS_MAX} 条，收到 {len(chunk_ids)} 条",
        )
    ids: list[int] = []
    for raw in chunk_ids:
        try:
            ids.append(int(raw))  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise ToolInputError("INVALID_INPUT", f"chunk_id 不是整数：{raw!r}") from exc
    run = ai_audit.get_run(db, run_id=run_id, token_id=token_id)
    snapshot_ids = {int(v) for v in (run.source_version_ids or [])}
    if not snapshot_ids:
        return {
            "unavailable": {
                "code": ai_search.BANK_SOURCE_NOT_CONFIGURED,
                "message": f"本次运行启动时无可检索资料（状态 {run.source_status!r}）",
                "status": run.source_status,
                "context": {"run_id": int(run.id), "bank_id": run.bank_id},
            },
            "chunks": [],
            "out_of_scope_chunk_ids": [],
        }

    rows = list(
        db.execute(
            select(SourceChunk, SourceDocument.title)
            .join(
                SourceDocumentVersion,
                SourceDocumentVersion.id == SourceChunk.source_version_id,
            )
            .join(
                SourceDocument,
                SourceDocument.id == SourceDocumentVersion.document_id,
            )
            .where(SourceChunk.id.in_(ids))
        ).all()
    )
    by_id = {chunk.id: (chunk, title) for chunk, title in rows}
    chunks: list[dict[str, object]] = []
    out_of_scope: list[int] = []
    for chunk_id in ids:  # 保持调用方给的顺序（§10.2：按顺序排列）
        found = by_id.get(chunk_id)
        if found is None or int(found[0].source_version_id) not in snapshot_ids:
            # 不存在与"存在但不属于本次运行快照"对外都是同一种结果：
            # 不给任何探测他人 chunk_id 的信号。
            out_of_scope.append(chunk_id)
            continue
        chunk, title = found
        chunks.append(
            {
                "chunk_id": int(chunk.id),
                "source_version_id": int(chunk.source_version_id),
                "title": title,
                "ordinal": int(chunk.ordinal),
                "locator": chunk.locator,
                "content": str(chunk.content),
                "char_count": int(chunk.char_count),
            }
        )
    return {"chunks": chunks, "out_of_scope_chunk_ids": out_of_scope}


# ------------------------------------------------------------------ P4 审计运行工具


def start_bank_audit(
    db: Session, *, token_id: int | None, bank_id: object,
    page_size: object = None, resume_key: object = None,
) -> dict[str, object]:
    """启动审计运行（快照）；相同 resume key 幂等返回原运行。"""

    return ai_audit.start_run(
        db, token_id=int(token_id or 0), bank_id=bank_id,
        page_size=page_size, resume_key=resume_key,
    )


def get_audit_page(
    db: Session, *, token_id: int | None, run_id: object,
    cursor: object, limit: object = None,
) -> dict[str, object]:
    return ai_audit.get_audit_page(
        db, run_id=run_id, token_id=token_id, cursor=cursor, limit=limit
    )


def validate_question_candidate(
    db: Session, *, token_id: int | None, run_id: object, question_id: object,
    kind: object, candidate: object, citations: object, risk_flags: object = None,
) -> dict[str, object]:
    return ai_audit.validate_candidate(
        db, run_id=run_id, token_id=token_id, question_id=question_id,
        kind=kind, candidate=candidate, citations=citations, risk_flags=risk_flags,
    )


def submit_audit_proposals(
    db: Session, *, token_id: int | None, run_id: object,
    idempotency_key: object, items: object,
) -> dict[str, object]:
    return ai_audit.submit_proposals(
        db, run_id=run_id, token_id=int(token_id or 0),
        idempotency_key=idempotency_key, items=items,
    )


def get_audit_status(
    db: Session, *, token_id: int | None, run_id: object,
) -> dict[str, object]:
    return ai_audit.audit_status(db, run_id=run_id, token_id=token_id)


def finish_bank_audit(
    db: Session, *, token_id: int | None, run_id: object, cursor: object,
    summary: object = None, partial: object = False,
) -> dict[str, object]:
    return ai_audit.finish_run(
        db, run_id=run_id, token_id=token_id, cursor=cursor,
        summary=summary, partial=partial,
    )


def withdraw_audit_proposal(
    db: Session, *, token_id: int | None, run_id: object, item_id: object,
) -> dict[str, object]:
    return ai_audit.withdraw_proposal(
        db, run_id=run_id, token_id=token_id, item_id=item_id
    )
