"""MCP 只读工具的业务实现（`AiMcpIntegration.md` §10.2 的 P3 子集 + §8 契约）。

§10.1 的硬规矩：**MCP 层不得直接操作 ORM** —— 本模块就是那个「service 层」，
`/mcp` 端点只做协议翻译，所有数据访问都走这里。P3 实现四个只读工具：

- `resolve_bank`：重名返回 ``ambiguous``，绝不自动选择（AC-AI-16）；
- `get_bank_ai_context`：§8.1 的上下文结构 + §8.2 能力矩阵；
- `search_bank_sources`：委托 `ai_search`，无资料时返回**结构化 unavailable**
  而不是空结果冒充"没有证据"（§8.3）；
- `read_source_chunks`：一次 ≤20 条、只读**绑定版本内**的 chunk（AC-AI-18），
  没有任何按路径/任意 ID 读文件的口子。

**关于 run_id**：§10.2 给 search/read 的输入写的是 ``run_id``（审计运行快照），
但审计运行是 P4 的东西（`ai_audit_runs`）。P3 阶段边界用**题库绑定**收口：
以 ``bank_id`` 为输入，范围 = 该题库绑定的版本。P4 落地 run 快照后把输入
收紧为 run_id ∩ 绑定，本文档串与工具 schema 会同步更新 —— 边界只会更紧，
不会更松。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.services import ai_search
from app.services.ai_embedding import EmbeddingError

__all__ = [
    "TOOL_NAMES",
    "ToolInputError",
    "resolve_bank",
    "get_bank_ai_context",
    "search_bank_sources_tool",
    "read_source_chunks",
]

#: P3 的只读工具白名单。`/mcp` 的 tools/list 与 tools/call 都以它为准 ——
#: 白名单之外的名字根本不存在，这就是 AC-AI-17 的落实方式。
TOOL_NAMES: tuple[str, ...] = (
    "resolve_bank",
    "get_bank_ai_context",
    "search_bank_sources",
    "read_source_chunks",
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


class ToolInputError(ValueError):
    """工具入参不合法。``code`` 是给 Agent 的稳定错误码。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def as_dict(self) -> dict[str, object]:
        return {"code": self.code, "message": self.message}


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
    bank_id: object,
    query: object,
    mode: object = ai_search.MODE_HYBRID,
    top_k: object = ai_search.DEFAULT_LIMIT,
) -> dict[str, object]:
    """检索工具。业务异常在这里翻译成**结构化 payload**（而不是让
    JSON-RPC 层去猜 500 还是 400），且绝不用空结果冒充"没有证据"（§8.3）。"""

    if not isinstance(query, str) or not query.strip():
        raise ToolInputError("INVALID_QUERY", "query 不能为空")
    bank_key = _int_arg(bank_id, field="bank_id")
    if db.get(QuestionBank, bank_key) is None:
        raise ToolInputError("BANK_NOT_FOUND", f"题库不存在：{bank_id}")
    if not ai_search.query_terms(query):
        # 纯标点查询会让 like 变成 `%%` 全表匹配 —— 在工具层就拒绝。
        raise ToolInputError("INVALID_QUERY", "query 里没有任何可用的检索词")
    if mode is not None and not isinstance(mode, str):
        raise ToolInputError("INVALID_INPUT", f"mode 必须是字符串，收到 {mode!r}")
    top_k_value = _int_arg(top_k, field="top_k") if top_k is not None else None
    try:
        outcome = ai_search.search_bank_sources(
            db,
            bank_id=bank_key,
            query=query,
            mode=str(mode) if mode is not None else ai_search.MODE_HYBRID,
            limit=top_k_value if top_k_value is not None else ai_search.DEFAULT_LIMIT,
        )
    except ai_search.SourceUnavailable as exc:
        # 无资料 / 处理中 / 失败 / stale：返回带处理状态的结构化 unavailable。
        return {"unavailable": exc.as_dict(), "results": [], "degraded": True}
    except EmbeddingError as exc:
        # 语义腿的 embedding 服务本身不可用（关闸/未配置/超时…）：
        # semantic 模式走到这里说明服务层判定不能降级，如实上报。
        return {
            "unavailable": {
                "code": exc.code,
                "message": str(exc),
                "status": ai_search.SOURCE_READY,
                "context": exc.context or {},
            },
            "results": [],
            "degraded": True,
        }
    return outcome.as_dict()


# -------------------------------------------------------------------- read_source_chunks


def read_source_chunks(
    db: Session, *, bank_id: object, chunk_ids: object
) -> dict[str, object]:
    """按 ID 读原文块。四条硬边界（AC-AI-18）：

    1. 一次最多 20 条（§10.2）；
    2. 可读范围与**检索完全相同**（Q55/AUD-AI-05）：当前题库绑定且
       `is_active=true`、版本 `ready`。停用一份资料必须立刻阻止 Agent 读它 ——
       否则"停用"只是让检索看不见，而按 ID 直读仍能把正文取走；
    3. 越界（不属于该题库）、已停用、未就绪、不存在的 ID **对外是同一种结果**：
       逐条报 ``out_of_scope``，不给任何探测他人 chunk_id 的信号；
    4. 没有"按页码/路径随便读"的入口 —— 页码范围参数留给 P4 的 run 快照，
       现在加了也只是把越界检查做两遍。

    判定直接复用 `ai_search.bank_source_state()`：读取与检索共用同一个可用范围
    函数，两处口径不会再各自漂移（这正是 Q55 的根因）。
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
    bank_key = _int_arg(bank_id, field="bank_id")
    bank = db.get(QuestionBank, bank_key)
    if bank is None:
        raise ToolInputError("BANK_NOT_FOUND", f"题库不存在：{bank_id}")

    #: 注意不传 profile_id：按 ID 读取的是**原文**，不需要向量。
    #: 所以 stale（换过 profile 没重建）不影响这里，但 active/ready 必须满足。
    state = ai_search.bank_source_state(db, bank_key)
    bound_version_ids = state.retrievable_version_ids
    if not bound_version_ids:
        return {
            "unavailable": {
                "code": ai_search.BANK_SOURCE_NOT_CONFIGURED,
                "message": state.message,
                "status": state.status,
                "context": {"bank_id": bank_key},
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
        if found is None or found[0].source_version_id not in bound_version_ids:
            # 不存在与"存在但不属于这个题库"对外都是同一种结果：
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
