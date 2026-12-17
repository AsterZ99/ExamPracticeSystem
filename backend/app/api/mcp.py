"""MCP 只读端点：`POST /mcp`（`AiMcpIntegration.md` §10.1/§10.2 的 P3 子集）。

**为什么手写 JSON-RPC 而不是引官方 `mcp` SDK**：

- §10.1 只要求「标准远程 Streamable HTTP + 挂到 FastAPI + 业务下沉 service」，
  P3 的工具面只有四个只读工具、无服务端推送（无 SSE 需求）、无会话状态 ——
  这恰好是 Streamable HTTP 里「无状态 JSON 应答」这一档最薄的切片。
- 仓库一贯零新增依赖（P2 的 embedding 客户端为此用 stdlib urllib）；
  官方 SDK 会带进它自己的传输栈与快速演进的版本面，换来的能力（SSE、
  会话、OAuth）在局域网第一阶段的边界里一样都用不上。
- 工具白名单（AC-AI-17）靠一张 schema 表 + 一个 dict 分发就能逐条测试；
  SDK 反而把「到底暴露了什么」藏进注册器里。

协议覆盖面（P3 所需的最小集）：`initialize` / `notifications/initialized` /
`ping` / `tools/list` / `tools/call`，JSON-RPC 2.0，响应一律
``application/json``（Streamable HTTP 允许 JSON 或 SSE 二选一，无状态服务器
不维护 `Mcp-Session-Id`）。协议层错误走 JSON-RPC error；工具业务错误走
``isError=true`` 的正常 result（MCP 约定）。

**鉴权顺序**（Q62/RA-AI-04 收紧）：`MCP_ENABLED` 闸门（503，router 级依赖）
→ **Bearer 校验（401）** → 协议分类与处理。校验在**一切协议分类之前**：
JSON 解析失败、无 id 通知、非法 JSON-RPC 这些早年会在鉴权前返回的路径，
现在也必须先递令牌 —— 无令牌的 `notifications/initialized` 得到的是 401
而不是 202，否则 AC-AI-15 的「无令牌访问 MCP 被拒绝」就有了一条旁路。
闸门在最前，与资料库闸门的实测顺序一致。

**审计**（AC-AI-19、Q56/AUD-AI-06、Q63/RA-AI-05）：每次 `tools/call` 都写
`mcp_audit_events`，字段只有调用者/工具/资源/状态/耗时/条数 ——
query 全文、chunk 正文、令牌明文**进不了**这个表（`record_audit`
的参数形状就是白名单）。**被拒的调用同样留痕**，否则"试过但没成"会在审计里
完全消失：鉴权失败、畸形 `params`、未知工具、`arguments` 形状错误、未知方法、
协议级 400 各写一条 `denied`；工具层的未预期异常落一条 `error` ——
不存在"调用过但审计里没有"的路径。其中只有**鉴权失败**一条特殊 ——
它不写请求里 Bearer 的任何片段（那可能是调用者自编的、也可能是撤销令牌
的真实前缀），只写固定的 `ANONYMOUS_TOKEN_PREFIX`。
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from fastapi import APIRouter, Depends, Header, Request, Response, status
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.core.features import require_mcp_enabled
from app.models.mcp_token import McpAccessToken
from app.services import ai_mcp_tokens, ai_mcp_tools, ai_search
from app.services.ai_mcp_tokens import TokenAuthError

router = APIRouter(tags=["mcp"])

logger = logging.getLogger(__name__)

#: 本服务器实现的 MCP 协议版本（Streamable HTTP 世代）。initialize 时回给客户端。
PROTOCOL_VERSION = "2025-06-18"

SERVER_INFO = {"name": "exam-practice-system", "version": "p4-audit-staging"}

_JSONRPC_PARSE_ERROR = -32700
_JSONRPC_INVALID_REQUEST = -32600
_JSONRPC_METHOD_NOT_FOUND = -32601
_JSONRPC_INVALID_PARAMS = -32602

_JSON = "application/json"


# --------------------------------------------------------------------- 工具 schema


def _tool_schema(
    name: str, description: str, properties: dict[str, Any], required: list[str]
) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required,
        },
    }


#: Q133：候选类型枚举与边界说明（submit 与 validate 共用）。
_KIND_SCHEMA: dict[str, Any] = {
    "type": "string",
    "enum": [
        "format_fix", "structural_fix", "language_fix",
        "factual_fix", "answer_fix", "generate_explanation",
        "revise_explanation", "suspected_issue",
    ],
    "description": "改哪个字段决定 kind：只改 `answer` 用 "
    "`answer_fix`；改题干/选项/解析等事实性内容用 `factual_fix`"
    "（`format_fix`/`structural_fix`/`language_fix` 用于纯排版、"
    "结构与语言表述）；生成解析用 `generate_explanation`、"
    "修订已有解析用 `revise_explanation`；只提出问题、不改动"
    "题目用 `suspected_issue`（此时不要传 candidate）。",
}

#: Q133：候选载荷与引用列表的元素契约。`submit_audit_proposals` 与
#: `validate_question_candidate` 原先只有后者靠一句「与 submit 相同」指回
#: 前者，调用方必须先读另一个工具才能构造参数；现在两处引用**同一份**
#: 定义，validate 也带完整的元素 schema。
_AFTER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "minProperties": 1,
    "description": "要修改的字段与值，只允许 "
    "content/options/answer/explanation/tags；可以只传要改的字段"
    "（至少一个，只传 explanation 生成/修订解析是合法的）。"
    "options 写入侧**同时接受 list 与 dict**："
    "list 是字符串数组，校验时按下标 0→A、1→B…"
    "映射为字母键，落库保持提交形态；dict 的键"
    "为非空字符串（如 \"A\"）、值为字符串。读取"
    "侧（get_audit_page）恒返回题库存储形态"
    "（现网为 list）。修改证据字段（answer/"
    "explanation/options）或题干任何改写必须"
    "携带 citations，否则 "
    "CITATION_REQUIRED_FOR_EVIDENCE；无原文"
    "题库的 explanation 一律不可修改，纯空白"
    "修正同样被拒",
    "properties": {
        "content": {"type": "string"},
        "options": {
            "type": ["object", "array"],
            "description": "dict 形态：键为非空"
            "字符串、值为字符串；list 形态："
            "字符串数组，下标 0→A、1→B… 映射为"
            "字母键参与校验，落库保持提交形态；"
            "读取侧（get_audit_page）恒返回"
            "题库存储形态（现网 list）",
        },
        "answer": {
            "type": "string",
            "description": "判断题填 `正确`/`错误`（与题库存储一致；也接受 `对`/`错`）；选择题填**选项原文**"
            "（与题库现网存储一致，如 `F=ma`），也接受选项字母"
            "（如 `B`）；多选可用 JSON 数组，或 `,` / `，` / `、` 分隔的选项文本",
        },
        "explanation": {"type": "string"},
        "tags": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
}

_CANDIDATE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "修改载荷：修改类候选必填（缺失报 "
    "PAYLOAD_REQUIRED）；`kind=\"suspected_issue\"` 时**不要传** "
    "candidate（传了报 PAYLOAD_NOT_ALLOWED；不传时候选内部 required "
    "不生效）。base_question_hash 必须"
    "嵌在 candidate **内部**（放顶层无效），与读取时"
    "的题目基线不一致报 QUESTION_CHANGED；candidate."
    "before 由服务端构造，客户端提供的值一律忽略",
    "required": ["base_question_hash", "after"],
    "properties": {
        "base_question_hash": {
            "type": "string",
            "description": "读取该题时 get_audit_page "
            "返回的基线哈希（修改类候选必填）",
        },
        "after": _AFTER_SCHEMA,
    },
}

_CITATION_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["chunk_id", "excerpt"],
    "properties": {
        "chunk_id": {
            "type": "integer",
            "description": "原文块 ID"
            "（search_bank_sources/"
            "read_source_chunks 返回），必填",
        },
        "excerpt": {
            "type": "string",
            "description": "该 chunk 正文里逐字连续的原文摘录，**必填**"
            "（缺失报 CITATION_EXCERPT_EMPTY，正文里找不到报 "
            "CITATION_EXCERPT_MISMATCH）。省略号只允许单个 `…`"
            "（U+2026）出现在首/尾表示截断，不支持 `...`，"
            "中间不得出现省略号",
        },
    },
}

_CITATIONS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": "证据引用列表。excerpt 必须是 chunk "
    "正文中逐字连续的一段（仅首尾可带单个 `…`；缺失/"
    "不符分别报 CITATION_EXCERPT_EMPTY/"
    "CITATION_EXCERPT_MISMATCH）；chunk 必须在本次运行"
    "的资料快照内（CITATION_OUT_OF_SNAPSHOT）；摘录与"
    "题目明显无关会被拒绝（CITATION_IRRELEVANT）。"
    "引用只证明原文存在，不证明支持结论",
    "items": _CITATION_ITEM_SCHEMA,
}


#: tools/list 的返回。白名单即边界（AC-AI-17 的 P4 收窄口径）：
#: 暂存候选工具（submit_audit_proposals）可以有 —— 它只写审核暂存区；
#: 正式题目写入/删除/审批永远没有。列表就是全部能力面。
TOOL_DEFINITIONS: tuple[dict[str, Any], ...] = (
    _tool_schema(
        "resolve_bank",
        "按 ID 或名称解析题库；重名返回 ambiguous，由用户选择。",
        {"name_or_id": {"type": "string", "description": "题库 ID 或精确名称"}},
        ["name_or_id"],
    ),
    _tool_schema(
        "get_bank_ai_context",
        "题库 AI 上下文：资料状态（五态）、能力矩阵与说明。",
        {"bank_id": {"type": "integer"}},
        ["bank_id"],
    ),
    _tool_schema(
        "start_bank_audit",
        "启动一次题库审计运行：快照题目上界、资料版本与能力；"
        "相同 resume key 幂等返回原运行。",
        {
            "bank_id": {"type": "integer"},
            "page_size": {
                "type": "integer", "minimum": 1, "maximum": 50, "default": 20,
                "description": "每页题目数；同时是 get_audit_page.limit 的上限",
            },
            "resume_key": {"type": "string", "maxLength": 64},
        },
        ["bank_id"],
    ),
    _tool_schema(
        "get_audit_page",
        "分页读取运行范围内的题目：内容、base hash 与确定性规则问题。"
        "items[].rule_issues 是**题目自身**的确定性规则问题；候选引入的"
        "规则问题见 validate_question_candidate 的 rule_issues（同名不同域）。"
        "只能读取运行启动时冻结成员范围内的题目。游标为确认制：首次读页"
        "传 0；之后回传上一页的 next_cursor 表示已处理并索取下一页；响应"
        "丢失时重传已知游标会幂等重取同一页（redelivered=true，进度不动）；"
        "倒退越过确认点或跳页会被拒绝。取页只对 running 运行开放，"
        "已结束的运行返回 RUN_CLOSED。",
        {
            "run_id": {"type": "integer"},
            "cursor": {"type": "integer", "minimum": 0},
            "limit": {
                "type": "integer", "minimum": 1, "maximum": 50,
                "description": "本页条数；不得超过启动时的 page_size"
                "（超出报 INVALID_PAGE_SIZE），不传则等于 page_size",
            },
        },
        ["run_id", "cursor"],
    ),
    _tool_schema(
        "search_bank_sources",
        "在**本次运行快照**的资料里检索，返回带 locator 的原文摘录。"
        "keyword 是字面匹配（ilike）：原文为英文时请改用**英文关键词**"
        "检索，无 embedding 时 hybrid 会降级为 keyword、无法跨语言召回。"
        "响应信封统一含 bank_id/mode/requested_mode/degraded/"
        "degraded_reason/source_status/results；运行启动时无可用资料或"
        "语义通道不可用时另带 unavailable 对象并保持 degraded=true，"
        "绝不用空结果冒充「没有证据」。",
        {
            "run_id": {"type": "integer"},
            "query": {"type": "string"},
            "mode": {
                "type": "string",
                "enum": list(ai_search.MODES),
                "default": "hybrid",
                "description": "keyword=字面匹配；semantic=语义检索"
                "（无 embedding profile 时返回 unavailable，不降级）；"
                "hybrid=两条腿融合，语义不可用时降级 keyword 并置 degraded=true",
            },
            "top_k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
        },
        ["run_id", "query"],
    ),
    _tool_schema(
        "read_source_chunks",
        "按 ID 读取**运行快照内**的原文块（含 locator），一次最多 20 条。",
        {
            "run_id": {"type": "integer"},
            "chunk_ids": {
                "type": "array",
                "items": {"type": "integer"},
                "minItems": 1,
                "maxItems": 20,
                "description": "要读取的原文块 ID（非空，一次最多 20 条）",
            },
        },
        ["run_id", "chunk_ids"],
    ),
    _tool_schema(
        "validate_question_candidate",
        "校验一个候选（不落库）：返回 errors/warnings/风险标记/规范化结果，"
        "以及是否可提交（can_submit）、是否可批量接受（can_batch_accept）。"
        "can_batch_accept 只是给调用方的布尔提示，submit_audit_proposals "
        "不接受该字段。candidate/citations 与 submit_audit_proposals 共用"
        "同一份元素 schema（本工具的 inputSchema 已内联，无需跨工具反推）；"
        "引用只证明原文存在，"
        "不证明支持结论，与被改内容明显无关的引用会被拒绝"
        "（CITATION_IRRELEVANT）。返回的 rule_issues 指**候选引入**的规则"
        "问题，与 get_audit_page.items[].rule_issues（题目自身的问题）同名"
        "不同域。",
        {
            "run_id": {"type": "integer"},
            "question_id": {"type": "integer"},
            "kind": _KIND_SCHEMA,
            "candidate": _CANDIDATE_SCHEMA,
            "citations": _CITATIONS_SCHEMA,
            "risk_flags": {"type": "array",
                           "items": {"type": "string",
                                     "enum": ["insufficient_evidence",
                                              "source_conflict"]}},
        },
        ["run_id", "question_id", "kind"],
    ),
    _tool_schema(
        "submit_audit_proposals",
        "提交一批候选进入审核暂存区（一次最多 50 项）；批次键与条目键"
        "幂等，重复提交不产生重复行。错误形态分工：批次级整体失败"
        "（INVALID_INPUT/RUN_CLOSED 等，整批不落库）返回**顶层** error "
        "对象；单个条目校验失败不影响其余条目，以 "
        "results[].status=\"rejected\" 逐项返回（errors 内是 {code,message}）。"
        "引用只证明原文存在，不证明支持结论；与被改内容明显无关的引用"
        "会被拒绝（CITATION_IRRELEVANT）。",
        {
            "run_id": {"type": "integer"},
            "idempotency_key": {
                "type": "string", "maxLength": 64,
                "description": "批次级幂等键（非空）。同键重放会**原样返回"
                "首次结果**（replayed=true），不会处理本次请求里新增或变化的"
                "条目；要提交新条目请换批次键。批次键与条目键是两套独立"
                "命名空间：批次键去重整批，条目键去重单条",
            },
            "items": {
                "type": "array",
                "minItems": 1,
                "maxItems": 50,
                "description": "候选条目列表；每个条目必须自带条目级 "
                "idempotency_key（缺失报 INVALID_INPUT）",
                "items": {
                    "type": "object",
                    "required": ["question_id", "kind", "idempotency_key"],
                    "properties": {
                        "question_id": {"type": "integer"},
                        "kind": _KIND_SCHEMA,
                        "idempotency_key": {
                            "type": "string", "maxLength": 64,
                            "description": "条目级幂等键，必填（与批次键是"
                            "**独立命名空间**）；重复提交该项"
                            "报 duplicate 并回带原 proposal_id",
                        },
                        "summary": {"type": "string"},
                        "risk_flags": {
                            "type": "array",
                            "items": {"type": "string", "enum": [
                                "insufficient_evidence", "source_conflict",
                            ]},
                        },
                        "citations": _CITATIONS_SCHEMA,
                        "candidate": _CANDIDATE_SCHEMA,
                    },
                },
            },
        },
        ["run_id", "idempotency_key", "items"],
    ),
    _tool_schema(
        "get_audit_status",
        "查询运行状态与服务端统计：游标、检查数、候选数、疑似问题数、"
        "证据不足数、跳过解析数。",
        {"run_id": {"type": "integer"}},
        ["run_id"],
    ),
    _tool_schema(
        "finish_bank_audit",
        "收尾运行并返回服务端核对的最终统计。cursor 接受已确认游标或"
        "最后交付游标（自动确认最后一页）；快照内仍有未读题目时返回 "
        "AUDIT_INCOMPLETE，除非显式 partial=true；运行已完成时同游标重试"
        "幂等返回原终态（replayed=true）。partial 必须是布尔值。",
        {
            "run_id": {"type": "integer"},
            "cursor": {"type": "integer", "minimum": 0},
            "summary": {
                "type": "object",
                "description": "可选的运行摘要，自由结构；服务端原样保存，"
                "并在 start/status/finish 响应中以 summary 字段回显",
            },
            "partial": {"type": "boolean", "default": False},
        },
        ["run_id", "cursor"],
    ),
    _tool_schema(
        "withdraw_audit_proposal",
        "撤回本次运行中自己提交的**待审**候选（物理删除，候选内容不留痕，仅保留一条 "
        "MCP 调用审计 `mcp_audit_events`；已审结的必须走管理员驳回）。",
        {
            "run_id": {"type": "integer"},
            "item_id": {"type": "integer"},
        },
        ["run_id", "item_id"],
    ),
)

#: 每个 run 资源出现在哪个参数里（审计 resource_id 用）。
_RUN_TOOLS = frozenset(
    {
        "get_audit_page",
        "search_bank_sources",
        "read_source_chunks",
        "validate_question_candidate",
        "submit_audit_proposals",
        "get_audit_status",
        "finish_bank_audit",
        "withdraw_audit_proposal",
    }
)

#: §5.9 三种 scope 的层级（Q：谁能调什么工具）。
#: 层级语义：`proposals:write` ⊃ `questions:read` ⊃ `sources:read` ——
#: 一把单 scope 钥匙能调用**所有层级 ≤ 自己**的工具。读候选/提交候选必须
#: 持 `proposals:write`；读题目内容必须 ≥ `questions:read`；仅资料检索/读取
#: 与题库解析 ≥ `sources:read` 即可。一把 `sources:read` 钥匙永远提不了候选
#: （AC-AI-15 的 scope 维度、AC-AI-20 的机制基础）。
#:
#: 2026-12 审计修正：审核是「开跑 → 读页 → 收尾」的闭环，三个运行类工具
#: 与 `get_audit_page` 必须同档（level 2）。此前它们为 level 1，导致
#: `sources:read` 能开跑/收尾却读不到审核页。
_SCOPE_LEVELS: dict[str, int] = {
    "sources:read": 1,
    "questions:read": 2,
    "proposals:write": 3,
}

_TOOL_MIN_SCOPE_LEVEL: dict[str, int] = {
    "resolve_bank": 1,
    "get_bank_ai_context": 1,
    "search_bank_sources": 1,
    "read_source_chunks": 1,
    "start_bank_audit": 2,
    "get_audit_status": 2,
    "finish_bank_audit": 2,
    "get_audit_page": 2,
    "validate_question_candidate": 3,
    "submit_audit_proposals": 3,
    "withdraw_audit_proposal": 3,
}


def _required_scope_name(min_level: int) -> str:
    for scope, level in _SCOPE_LEVELS.items():
        if level == min_level:
            return scope
    return "sources:read"


def _tool_resource_id(name: str, args: dict[str, Any]) -> str | None:
    if name in _RUN_TOOLS:
        run_id = args.get("run_id")
        return str(run_id) if run_id is not None else None
    bank_id = args.get("bank_id") or args.get("name_or_id")
    return str(bank_id) if bank_id is not None else None


def _count_results(name: str, payload: dict[str, Any]) -> int:
    if name == "search_bank_sources":
        return len(payload.get("results") or [])
    if name == "read_source_chunks":
        return len(payload.get("chunks") or [])
    if name == "resolve_bank":
        return len(payload.get("banks") or [])
    if name == "get_audit_page":
        return len(payload.get("items") or [])
    if name == "submit_audit_proposals":
        return len(payload.get("results") or [])
    return 0


def _call_tool(
    db: Session, token: McpAccessToken, name: str, args: dict[str, Any]
) -> dict[str, Any]:
    """分发到 service 层。**scope 检查在这里**（层级语义见 `_TOOL_MIN_SCOPE_LEVEL`），
    run 资源的属主校验在 service 层（别人的 run 一律 RUN_NOT_FOUND）。"""

    min_level = _TOOL_MIN_SCOPE_LEVEL.get(name, 99)
    token_level = _SCOPE_LEVELS.get(token.scope, 0)
    if token_level < min_level:
        required = _required_scope_name(min_level)
        return {
            "isError": True,
            "payload": {
                "error": {
                    "code": "SCOPE_NOT_ALLOWED",
                    "message": f"令牌 scope 为 {token.scope!r}，"
                    f"该工具需要 {required!r} 或更高级别",
                }
            },
        }
    token_id = int(token.id) if token.id is not None else None
    try:
        if name == "resolve_bank":
            payload = ai_mcp_tools.resolve_bank(db, args.get("name_or_id"))
        elif name == "get_bank_ai_context":
            payload = ai_mcp_tools.get_bank_ai_context(db, args.get("bank_id"))
        elif name == "start_bank_audit":
            payload = ai_mcp_tools.start_bank_audit(
                db, token_id=token_id, bank_id=args.get("bank_id"),
                page_size=args.get("page_size"), resume_key=args.get("resume_key"),
            )
        elif name == "get_audit_page":
            payload = ai_mcp_tools.get_audit_page(
                db, token_id=token_id, run_id=args.get("run_id"),
                cursor=args.get("cursor"), limit=args.get("limit"),
            )
        elif name == "search_bank_sources":
            payload = ai_mcp_tools.search_bank_sources_tool(
                db,
                run_id=args.get("run_id"),
                token_id=token_id,
                query=args.get("query"),
                mode=args.get("mode"),
                top_k=args.get("top_k"),
            )
        elif name == "read_source_chunks":
            payload = ai_mcp_tools.read_source_chunks(
                db, run_id=args.get("run_id"), token_id=token_id,
                chunk_ids=args.get("chunk_ids"),
            )
        elif name == "validate_question_candidate":
            payload = ai_mcp_tools.validate_question_candidate(
                db, token_id=token_id, run_id=args.get("run_id"),
                question_id=args.get("question_id"), kind=args.get("kind"),
                candidate=args.get("candidate"), citations=args.get("citations"),
                risk_flags=args.get("risk_flags"),
            )
        elif name == "submit_audit_proposals":
            payload = ai_mcp_tools.submit_audit_proposals(
                db, token_id=token_id, run_id=args.get("run_id"),
                idempotency_key=args.get("idempotency_key"),
                items=args.get("items"),
            )
        elif name == "get_audit_status":
            payload = ai_mcp_tools.get_audit_status(
                db, token_id=token_id, run_id=args.get("run_id"),
            )
        elif name == "finish_bank_audit":
            payload = ai_mcp_tools.finish_bank_audit(
                db, token_id=token_id, run_id=args.get("run_id"),
                cursor=args.get("cursor"), summary=args.get("summary"),
                partial=args.get("partial"),
            )
        elif name == "withdraw_audit_proposal":
            payload = ai_mcp_tools.withdraw_audit_proposal(
                db, token_id=token_id, run_id=args.get("run_id"),
                item_id=args.get("item_id"),
            )
        else:  # 分发表与白名单脱节时的保险丝，正常到不了
            payload = {"error": {"code": "UNKNOWN_TOOL", "message": name}}
    except ai_mcp_tools.ToolInputError as exc:
        # Q90：业务错误路径先丢弃本次会话的任何未提交改动（例如失败
        # 收尾留下的游标赋值），审计事件提交不再夹带工具侧的状态变更。
        db.rollback()
        payload = {"error": exc.as_dict()}
    return {"isError": "error" in payload, "payload": payload}


def _result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(
    request_id: Any, code: int, message: str, data: Any = None
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": err}


def _json_response(payload: dict[str, Any], status_code: int = 200) -> Response:
    return Response(
        content=json.dumps(payload, ensure_ascii=False),
        status_code=status_code,
        media_type=_JSON,
    )


def _tool_text_result(payload: dict[str, Any]) -> dict[str, Any]:
    """MCP 约定：工具执行结果包在 content 里；structuredContent 给
    能读结构化数据的客户端。isError 表示"工具跑了但业务上失败"。"""

    return {
        "content": [
            {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}
        ],
        "structuredContent": payload,
        "isError": bool(payload.get("isError")),
    }


# --------------------------------------------------------------------- 核心分发


def _handle_request(db: Session, bearer: str | None, body: dict[str, Any]) -> Response:
    """鉴权 + 协议分发（同步，跑在线程池里）。

    `_handle_payload` 已经在原始字节层面先鉴权过一次（Q62/RA-AI-04）；
    这里保留完整的「鉴权 → 分发」形状，是因为协议分发的单测直接调它。
    请求路径的鉴权会执行两次（各一次哈希查询），换来的是两条入口
    共享同一套拒绝/审计语义，不各自漂移。
    """

    method = body.get("method")
    request_id = body.get("id")

    # ---- 鉴权（在协议处理之前；失败也留审计，但不回显令牌的任何部分） ----
    try:
        token = ai_mcp_tokens.authenticate(db, bearer)
    except TokenAuthError as exc:
        # Q56/AUD-AI-06：**不**把请求里的 Bearer 片段写进审计。
        # 那个字符串可能完全是调用者编的（未认证的人可以往审计表里写内容），
        # 对撤销/过期令牌还会把真实前缀留痕。没通过校验就没有名字。
        ai_mcp_tokens.record_audit(
            db,
            token_prefix=ai_mcp_tokens.ANONYMOUS_TOKEN_PREFIX,
            token_id=None,
            tool=str(method)[:50],
            status="denied",
            duration_ms=0,
            result_count=0,
            resource_id=None,
        )
        return _json_response(
            _error(request_id, -32001, exc.message, {"reason": exc.reason}),
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    return _dispatch(db, token, body)


def _dispatch(db: Session, token: McpAccessToken, body: dict[str, Any]) -> Response:
    """协议分发（调用方必须已完成鉴权）。畸形 `params` 在这里被挡下
    （Q63/RA-AI-05）—— 它们过去会以 `AttributeError` 变成未审计的 500。"""

    method = body.get("method")
    request_id = body.get("id")

    if method == "initialize":
        return _json_response(
            _result(
                request_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            )
        )
    if method == "ping":
        return _json_response(_result(request_id, {}))
    if method == "tools/list":
        return _json_response(_result(request_id, {"tools": list(TOOL_DEFINITIONS)}))
    if method == "tools/call":
        params = body.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            # Q63/RA-AI-05：`params` 形状先于一切取值检查 —— 旧代码的
            # `params.get(...)` 对数组/字符串会抛 AttributeError 变成 500。
            ai_mcp_tokens.record_audit(
                db,
                token_prefix=token.token_prefix,
                token_id=token.id,
                tool=str(method)[:50],
                status="denied",
                duration_ms=0,
                result_count=0,
                resource_id=None,
            )
            return _json_response(
                _error(request_id, _JSONRPC_INVALID_PARAMS, "params 必须是对象")
            )
        name = params.get("name")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(name, str) or name not in ai_mcp_tools.TOOL_NAMES:
            ai_mcp_tokens.record_audit(
                db,
                token_prefix=token.token_prefix,
                token_id=token.id,
                tool=str(name)[:50],
                status="denied",
                duration_ms=0,
                resource_id=None,
            )
            # 未知工具是协议层错误（-32601），不是工具执行失败。
            return _json_response(
                _error(request_id, _JSONRPC_METHOD_NOT_FOUND, f"未知工具：{name}")
            )
        if not isinstance(arguments, dict):
            # Q56/AUD-AI-06：入参形状错误也要留审计 —— 否则"调用过但参数不对"
            # 这类尝试会在审计里完全消失，形成一个操作盲区。
            ai_mcp_tokens.record_audit(
                db,
                token_prefix=token.token_prefix,
                token_id=token.id,
                tool=str(name)[:50],
                status="denied",
                duration_ms=0,
                result_count=0,
                resource_id=None,
            )
            return _json_response(
                _error(request_id, _JSONRPC_INVALID_PARAMS, "arguments 必须是对象")
            )
        started = time.perf_counter()
        try:
            outcome = _call_tool(db, token, str(name), arguments)
        except Exception as exc:  # noqa: BLE001 - 工具异常绝不能变成未审计的 500
            # Q63/RA-AI-05 的最后防线：协议层已挡住已知畸形，这里是万一服务层
            # 还有漏网异常时的兜底 —— 调用者拿到 isError=true 的结构化结果，
            # 审计里留下一条 error，而不是一个没有审计记录的 HTTP 500。
            logger.exception("MCP 工具 %s 执行出现未预期异常", name)
            # Q69/TA-AI-05：工具查询若触发了 PostgreSQL 的 SQL 错误，当前事务
            # 已进入 aborted 状态 —— 不先回滚的话，随后的审计 INSERT/commit
            # 也会跟着失败，兜底就名存实亡。回滚丢弃的是失败事务的残留，
            # 不影响已提交的数据。
            db.rollback()
            outcome = {
                "isError": True,
                "payload": {
                    "error": {
                        "code": "INTERNAL_ERROR",
                        "message": f"工具执行出现未预期异常：{type(exc).__name__}",
                    }
                },
            }
        duration_ms = int((time.perf_counter() - started) * 1000)
        payload: dict[str, Any] = outcome["payload"]
        if outcome["isError"]:
            # 业务失败（含 scope 拒绝）以 MCP 约定的 isError=true 正常返回。
            payload = {**payload, "isError": True}
        try:
            ai_mcp_tokens.record_audit(
                db,
                token_prefix=token.token_prefix,
                token_id=token.id,
                tool=str(name),
                status="error" if outcome["isError"] else "ok",
                duration_ms=duration_ms,
                result_count=_count_results(str(name), payload),
                resource_id=_tool_resource_id(str(name), arguments),
            )
            ai_mcp_tokens.touch_last_used(db, token)
        except Exception:  # noqa: BLE001 - 审计失败不吞调用结果（Q69/TA-AI-05）
            # 连接级故障时审计落不了库：结构化结果照常返回给调用者，
            # 这里留下明确的"不可审计"运维日志，而不是把 500 冒上去。
            logger.error(
                "MCP 工具 %s 的审计写入失败（连接可能不可用），结果仍返回给调用者",
                name,
                exc_info=True,
            )
            db.rollback()
        return _json_response(
            _result(request_id, _tool_text_result(payload)),
        )

    # 未实现的方法：已认证调用者的越界尝试，同样要留审计（Q56/AUD-AI-06）。
    ai_mcp_tokens.record_audit(
        db,
        token_prefix=token.token_prefix,
        token_id=token.id,
        tool=str(method)[:50],
        status="denied",
        duration_ms=0,
        result_count=0,
        resource_id=None,
    )
    return _json_response(
        _error(request_id, _JSONRPC_METHOD_NOT_FOUND, f"未知方法：{method}")
    )


# --------------------------------------------------------------------- 端点本体

_PARSE_ERROR = "parse_error"
_NOTIFICATION = "notification"
_INVALID = "invalid"
_REQUEST = "request"

#: 解析不出方法名时的审计占位。固定字符串 —— 未认证请求体里的内容不可信。
_UNKNOWN_METHOD_PLACEHOLDER = "(unparsed)"

#: Q68/TA-AI-04：鉴权失败路径的审计只可能记录这些**协议方法名**。
#: 未认证请求体里的其他任何字符串（含恶意构造的 method）一律落占位符 ——
#: 截断存储不是匿名化：`record_audit()` 会原样保存 `tool[:50]`，等于给了
#: 匿名调用者一条往审计表写自选内容的通道。白名单里的名字不含请求可控部分，
#: 落库是安全的。
_KNOWN_PROTOCOL_METHODS = frozenset(
    {"initialize", "ping", "tools/list", "tools/call"}
)


def _best_effort_method(raw: bytes) -> str:
    """鉴权失败时审计里的 `tool` 字段取什么。

    只认**白名单内的协议方法名**：解析失败、形状不对、或 method 是任何
    其他字符串，都给固定占位。宁可少记，也绝不能把未认证请求体里的
    任意字符串当成工具名写进审计表（Q68/TA-AI-04）。
    """

    try:
        body: Any = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _UNKNOWN_METHOD_PLACEHOLDER
    method = body.get("method") if isinstance(body, dict) else None
    if isinstance(method, str) and method in _KNOWN_PROTOCOL_METHODS:
        return method
    return _UNKNOWN_METHOD_PLACEHOLDER


def _classify_body(raw: bytes) -> tuple[str, dict[str, Any] | None]:
    """协议入口的**纯函数**分类：解析错误 / 通知 / 非法请求 / 正常请求。

    提炼出来是为了让分类逻辑可以脱离 HTTP 层直接单测 —— 通知判定、
    jsonrpc 版本检查这些分支在 HTTP 之外就能逐条钉住。
    """

    try:
        body: Any = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _PARSE_ERROR, None
    if not isinstance(body, dict):
        return _INVALID, None
    if body.get("id") is None or str(body.get("method") or "").startswith(
        "notifications/"
    ):
        # 通知（或无 id 的调用）无需应答。
        return _NOTIFICATION, body
    if body.get("jsonrpc") != "2.0" or not body.get("method"):
        return _INVALID, body
    return _REQUEST, body


def _handle_payload(db: Session, bearer: str | None, raw: bytes) -> Response:
    """原始字节层的入口：**先鉴权，再分类**（Q62/RA-AI-04）。

    过去 JSON 解析错误、无 id 通知、非法 JSON-RPC 都在 Bearer 校验之前就
    返回了 —— 无令牌的 `notifications/initialized` 也能拿到 202，AC-AI-15
    的「无令牌访问被拒绝」存在一条旁路。现在这三个路径同样必须先递令牌；
    已认证调用者的协议级错误（解析失败、非法请求）也补一条 `denied` 审计，
    让「试过但没成」不留盲区。
    """

    try:
        token = ai_mcp_tokens.authenticate(db, bearer)
    except TokenAuthError as exc:
        ai_mcp_tokens.record_audit(
            db,
            token_prefix=ai_mcp_tokens.ANONYMOUS_TOKEN_PREFIX,
            token_id=None,
            tool=_best_effort_method(raw),
            status="denied",
            duration_ms=0,
            result_count=0,
            resource_id=None,
        )
        return _json_response(
            _error(None, -32001, exc.message, {"reason": exc.reason}),
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    kind, body = _classify_body(raw)
    if kind == _PARSE_ERROR:
        ai_mcp_tokens.record_audit(
            db,
            token_prefix=token.token_prefix,
            token_id=token.id,
            tool=_UNKNOWN_METHOD_PLACEHOLDER,
            status="denied",
            duration_ms=0,
            result_count=0,
            resource_id=None,
        )
        return _json_response(
            _error(None, _JSONRPC_PARSE_ERROR, "请求体不是合法 JSON"),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    if kind == _NOTIFICATION:
        # 通知无需应答（Streamable HTTP：202 空响应）。能走到这里说明令牌
        # 已经通过校验 —— 无令牌的通知在上面就被 401 拦下了。
        return Response(status_code=status.HTTP_202_ACCEPTED)
    if kind == _INVALID:
        ai_mcp_tokens.record_audit(
            db,
            token_prefix=token.token_prefix,
            token_id=token.id,
            tool=str(body.get("method"))[:50] if body else _UNKNOWN_METHOD_PLACEHOLDER,
            status="denied",
            duration_ms=0,
            result_count=0,
            resource_id=None,
        )
        return _json_response(
            _error(
                body.get("id") if body else None,
                _JSONRPC_INVALID_REQUEST,
                "不是合法的 JSON-RPC 2.0 请求",
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    assert body is not None  # kind == _REQUEST
    return _dispatch(db, token, body)


@router.post("/mcp", dependencies=[Depends(require_mcp_enabled)])
async def mcp_endpoint(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Streamable HTTP 入口（无状态）。协议覆盖面见模块 docstring。"""

    raw = await request.body()
    bearer = None
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization[7:].strip()

    # 同步 DB 逻辑放进线程池，不占事件循环。
    return await run_in_threadpool(_handle_payload, db, bearer, raw)
