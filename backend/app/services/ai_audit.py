"""P4 审计运行与候选暂存的服务层（`AiMcpIntegration.md` §5.7/§5.8/§8/§9.1）。

MCP 层不得直接操作 ORM —— 本模块是审计域的 service 层，`/mcp` 只做协议
翻译。职责与不变量：

- **run 是快照**（AC-AI-26）：`start_run` 冻结题目 ID 上界、可检索版本列表
  与五态 status；之后的检索/读取/引用校验全部以快照为准。题库后来绑定
  新资料只会影响**新**运行。
- **两层校验同源**（AC-AI-24）：`_validate_item` 被 validate 工具与 submit
  流程共用，无原文时解析/事实/答案类候选在**两层**都被拒 —— 不存在
  "validate 放水、submit 再拦"或反过来的窗口。Q115/Q116 起，无引用候选
  改动证据字段（answer/explanation/options，以及 content）在提交侧被
  CITATION_REQUIRED_FOR_EVIDENCE 拒绝，审批侧按同一判定复拦。Q117-Q120
  曾为 content 保留"安全变换白名单"（宽度折叠、空白与句读装饰的上下文
  忽略），但第二十四轮审计 Q121 证明字符邻居区分不了排版与**被考察
  字面量**：引号内的 `好。`→`好`、`a b`→`ab`、全角 `Ａ`→`A` 都改变了
  题目要问的对象，白名单整体移除 —— content 的任何改写都是证据变更、
  必须携带支撑新内容的 citation，纯排版需求由管理员在题目编辑页处理。
  Q125 起引用还要过最低相关性判据（`citation_relevance_issue`，提交与
  审批两层共用）：摘录逐字正确但与题目明显无关（张冠李戴）以
  CITATION_IRRELEVANT 结构化拒绝，检查点在改题/写引用之前 ⇒ 零部分写入；
  主题与证据分属不同书写系统（一方含 CJK、另一方完全不含）时跳过判定
  —— 跨脚本词面不可比（中文题干引用英文原文），保守放行；同脚本英文
  另滤英文虚词（the/is/of 等，见 `_RELEVANCE_EN_STOPWORDS`），虚词不算
  内容证据。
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
import unicodedata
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
from app.services.source_extract import LITERAL_HASH_ALGO, content_hash_of

__all__ = [
    "ToolInputError",
    "AuditRuleIssue",
    "base_question_hash",
    "citation_relevance_issue",
    "evidence_subject_text",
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


def _option_letter(index: int) -> str:
    """list 形态 options 的下标 → 字母键（0→A、1→B…，26 之后 AA、AB…）。"""

    letters = ""
    index += 1
    while index > 0:
        index, rem = divmod(index - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters


def _options_view(raw: object) -> tuple[dict[str, str] | None, bool]:
    """Q124：把 options 的两种形态统一映射为「字母键 → 选项文本」视图。

    `questions.options` 现网存取都是 **list**（选项文本数组，见
    `answers.py` 的写入口径），旧数据与 AI 内部契约用 ``{"A": ...}``
    dict —— 确定性规则此前只认 dict，导致所有选择题恒报
    ``OPTIONS_EMPTY``。规则层两种形态都接受：

    - dict：键值原样（值转字符串），`from_list=False`；
    - list：按下标映射为字母键（0→A、1→B…），`from_list=True`；
    - 其余（None/字符串等）：`(None, False)`，按"没有结构化选项"处理。

    映射只发生在**校验视图**层，落库与读取形态不变（Q126）。
    """

    if isinstance(raw, dict):
        return {
            str(key): "" if value is None else str(value)
            for key, value in raw.items()
        }, False
    if isinstance(raw, list):
        return {
            _option_letter(index): "" if value is None else str(value)
            for index, value in enumerate(raw)
        }, True
    return None, False


def _list_answer_option_keys(answer: str, options: dict[str, str]) -> list[str]:
    """list 形态 options 的答案解析（现网写入口径见 `answers.py`）。

    解析优先级：① 纯字母键串（AI 内部契约兼容，如 ``"AB"``）；
    ② JSON 数组的选项文本（multiple 现网口径）；③ 旧式逗号/顿号分隔
    文本。每个片段按键字母或选项文本（忽略大小写与首尾空白）映射回
    键；任一片段解析失败返回空列表，由调用方按既有错误码报告。
    """

    if not answer:
        return []
    keys = list(options.keys())
    by_letter = {key: key for key in keys if len(key) == 1}
    if all(ch in by_letter for ch in answer):
        return [by_letter[ch] for ch in answer]

    tokens: list[str]
    try:
        parsed = json.loads(answer)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, list) and all(isinstance(t, str) for t in parsed):
        tokens = parsed
    else:
        tokens = re.split(r"[,，、]", answer)
    # 选项文本（忽略首尾空白与大小写）→ 字母键。
    by_text = {value.strip().casefold(): key for key, value in options.items()}
    resolved: list[str] = []
    for token in tokens:
        text = token.strip()
        if not text:
            continue
        if text in by_letter:
            resolved.append(by_letter[text])
            continue
        key = by_text.get(text.casefold())
        if key is None:
            return []
        resolved.append(key)
    return resolved


def _option_items(raw: object) -> list[tuple[str, str]] | None:
    """Q136/Q139：把 options 统一成「原键 → 文本」的有序列表。

    - list：键按下标生成 A/B/C…（正式存储形态）；
    - dict：保留**原始键**（可能不是 A 起始、也可能不连续），字母键按字母序
      排列，其余保持插入序；
    - 其余形态返回 None。

    保留原键是为了避免「先把 dict 拍平成 list 再按新下标解释答案」：键
    `B`/`D` 的选项拍平后下标是 0/1，按 A/B 解释会把答案指到错误选项。
    """

    if isinstance(raw, list):
        return [
            (_option_letter(index), "" if value is None else str(value))
            for index, value in enumerate(raw)
        ]
    if not isinstance(raw, dict):
        return None
    items = [(str(key), "" if value is None else str(value)) for key, value in raw.items()]
    if items and all(len(key) == 1 and key.isascii() and key.isalpha() for key, _ in items):
        items.sort(key=lambda pair: pair[0].upper())
    return items


def _formal_options(raw: object) -> list[str] | None:
    """Q136：把 options 统一成正式契约的文本数组（键序见 `_option_items`）。"""

    items = _option_items(raw)
    if items is None:
        return None
    return [text for _, text in items]


def _multiple_tokens(answer: object, by_text: dict[str, str]) -> list[str]:
    """Q141：把多选答案拆成条目，保持“正文优先”的语义。

    JSON 数组 / 列表 → 逐项；整串等于某个选项正文 → 单个正文；
    逗号/顿号分隔 → 分段；其余（含纯字母串）→ 原样一个 token，
    由调用方决定是否展开成字母键序列。
    """

    if isinstance(answer, (list, tuple, set)):
        return [str(item) for item in answer]
    text = str(answer or "").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, list):
        return [str(item) for item in parsed]
    if text.casefold() in by_text:
        return [text]
    parts = [part.strip() for part in re.split(r"[,，、]", text) if part.strip()]
    if len(parts) > 1:
        return parts
    return [text]


def _formal_answer(
    question_type: str,
    answer: object,
    options: list[str],
    keys: list[str] | None = None,
) -> object:
    """Q136/Q139：把答案规范化为正式口径（单选原文；多选 JSON 文本数组）。

    **原文优先且幂等**：答案已经等于某个选项原文时原样返回，不再当成
    位置键解释 —— 否则选项正文恰好是 `A`/`B`/`C` 时，正式答案会被
    改成另一个选项（Q139）。字母只在原文匹配失败后才按键解析。

    无法解析的字母/文本保持原值，交给 `answers.py` 的正式校验器给结构化拒绝。
    """

    if question_type not in ("single", "multiple"):
        return answer
    key_list = list(keys) if keys is not None else [
        _option_letter(index) for index in range(len(options))
    ]
    view = {key: text for key, text in zip(key_list, options)}
    by_text = {value.strip().casefold(): value for value in options}
    text = str(answer).strip() if answer is not None else ""
    if question_type == "single":
        if text.casefold() in by_text:
            return by_text[text.casefold()]
        resolved = _list_answer_option_keys(text, view)
        if len(resolved) == 1:
            return view[resolved[0]]
        return text
    # Q141：多选逐项**原文优先**。JSON 数组里的 "A" 是选项正文，不再当字母键；
    # 只有整串既不是正文、也不是分隔文本时，才把纯字母串展开成键序列。
    tokens = _multiple_tokens(answer, by_text)
    if (
        len(tokens) == 1
        and tokens[0].strip().casefold() not in by_text
        and len(tokens[0].strip()) > 1
        and all(ch in view for ch in tokens[0].strip())
    ):
        tokens = list(tokens[0].strip())
    values: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        item = token.strip()
        if not item:
            continue
        if item.casefold() in by_text:
            value = by_text[item.casefold()]
        elif item in view:
            value = view[item]
        else:
            value = item  # 无法解析：保留原值，交给正式校验器拒绝
        folded = value.strip().casefold()
        if folded in seen:
            continue
        seen.add(folded)
        values.append(value)
    return json.dumps(values, ensure_ascii=False)


def formalize_after(question: Question, after: dict | None) -> dict:
    """Q136：把候选载荷规范化为主系统正式题目契约。

    只处理选择题（`single` / `multiple`）：

    - `options` 一律转成**文本数组**（dict 按键序展开，键映射见 `_option_items`）；
    - `answer` 里的选项字母转成**选项原文**；多选转成正式口径的
      JSON 数组（`answers.py` 的写入口径）。

    非选择题原样返回。规范化是幂等的：已经是正式形态的载荷不会被改动。
    """

    payload = dict(after or {})
    if question.type not in ("single", "multiple"):
        return payload
    raw_options = payload.get("options", question.options)
    items = _option_items(raw_options)
    if items is None:
        return payload
    keys = [key for key, _ in items]
    options = [text for _, text in items]
    if "options" in payload:
        payload["options"] = options
    # 答案只在**正式形态**下转换：题目本来就是 list，或本次同时提交了
    # options（转换后即落 list）。dict 选项是历史/AI 内部形态，答案字母
    # 保持原样留给正式校验器判定。
    if "answer" in payload and ("options" in payload or isinstance(raw_options, list)):
        payload["answer"] = _formal_answer(
            question.type, payload["answer"], options, keys
        )
    return payload


def formal_choice_payload(question: Question, after: dict | None) -> dict:
    """Q136/Q139：正式契约的最终校验 + 规范化（提交与审批共用，单次转换）。

    复用主系统 `answers.py` 的选择题校验：单选答案必须是某个选项原文，
    多选必须是非空、无重复、全部属于 options 的文本集合。无法表示成正式
    数据时抛结构化 `AFTER_FORMAL_CONTRACT_VIOLATION`，**不落库**。

    转换只做一次（不再 `formalize_after` + `_formal_answer` 连转两次），
    且 `_formal_answer` 原文优先 —— 预览、暂存、证据检查与最终写入因此
    看到的是同一个值（Q139）。
    """

    payload = dict(after or {})
    if question.type not in ("single", "multiple"):
        return payload
    from app.services.answers import (
        ChoiceAnswerValidationError,
        validate_choice_answer,
        validate_choice_options,
    )

    raw_options = payload.get("options", question.options)
    items = _option_items(raw_options)
    try:
        options = validate_choice_options([text for _, text in items or []])
        converted = _formal_answer(
            question.type,
            payload.get("answer", question.answer),
            options,
            [key for key, _ in items] if items else None,
        )
        answer = validate_choice_answer(question.type, options, converted)
    except ChoiceAnswerValidationError as exc:
        raise ToolInputError(
            "AFTER_FORMAL_CONTRACT_VIOLATION", str(exc)
        ) from exc
    # 只要提交了 options 就落正式 list；答案只在正式形态下改写（dict 历史
    # 形态保持原值，避免把字母写入按 dict 读取的旧题）。
    if "options" in payload:
        payload["options"] = options
    if "answer" in payload and ("options" in payload or isinstance(question.options, list)):
        payload["answer"] = answer
    return payload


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
    """§9.1 服务端确定性检查。只报告问题、建议值与字段级定位。

    Q124：`options` 同时接受 list（现网存储形态，按下标映射为字母键）
    与 dict（AI 内部契约形态）两种输入，两种形态跑同一套空键/空值检查。
    """

    issues: list[AuditRuleIssue] = []
    issues.extend(_text_issues("content", question.content))
    issues.extend(_text_issues("answer", question.answer))
    issues.extend(_text_issues("explanation", question.explanation))

    if not str(question.content or "").strip():
        issues.append(AuditRuleIssue("REQUIRED_EMPTY", "content", "题干为空"))
    if not str(question.answer or "").strip():
        issues.append(AuditRuleIssue("REQUIRED_EMPTY", "answer", "答案为空"))

    qtype = str(question.type or "")
    options, options_from_list = _options_view(question.options)
    if qtype in _OPTIONS_TYPES:
        if not options:
            issues.append(AuditRuleIssue("OPTIONS_EMPTY", "options", "选择题缺少选项"))
        else:
            keys = [str(k) for k in options.keys()]
            if not options_from_list:
                # 空键只可能出现在 dict 形态：list 形态的键是生成的字母。
                for key in keys:
                    if not key.strip():
                        issues.append(
                            AuditRuleIssue("OPTION_EMPTY", "options", "存在空选项键")
                        )
            for key in keys:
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
                if options_from_list:
                    # Q152：单选必须先做**整串原文匹配**——答案文本里可能含
                    # `，/、/,`（如选项本身就是「北京，上海」），无条件拆分会
                    # 系统性误报。原文命中即合法；否则才按字母键/拆分解析。
                    by_text = {str(v).strip().casefold() for v in options.values()}
                    if answer.casefold() not in by_text and len(
                        _list_answer_option_keys(answer, options)
                    ) != 1:
                        issues.append(
                            AuditRuleIssue(
                                "ANSWER_NOT_IN_OPTIONS",
                                "answer",
                                # message 不嵌 keys：否则改 options 会让 (code,
                                # field, message) 三元组变化，被误判为“新引入”。
                                f"单选答案 {question.answer!r} 不匹配任何选项文本，"
                                "也不是唯一字母键",
                            )
                        )
                elif len(answer) != 1 or (options and answer not in keys):
                    issues.append(
                        AuditRuleIssue(
                            "ANSWER_NOT_IN_OPTIONS",
                            "answer",
                            f"单选答案 {question.answer!r} 不是 options 中的单个键",
                        )
                    )
            else:  # multiple
                if not answer:
                    issues.append(AuditRuleIssue("ANSWER_EMPTY", "answer", "答案为空"))
                elif options_from_list:
                    # Q124：list 形态的 multiple 答案按现网口径是选项文本的
                    # JSON 数组/逗号分隔文本（或字母键串），不能按字符检查。
                    resolved = _list_answer_option_keys(answer, options)
                    if not resolved:
                        issues.append(
                            AuditRuleIssue(
                                "ANSWER_NOT_IN_OPTIONS",
                                "answer",
                                f"多选答案 {question.answer!r} 含不属于 options {keys}"
                                " 的项（可用的键或选项文本）",
                            )
                        )
                    elif len(set(resolved)) != len(resolved):
                        issues.append(
                            AuditRuleIssue(
                                "ANSWER_DUPLICATED",
                                "answer",
                                f"多选答案有重复项：{answer!r}",
                            )
                        )
                else:
                    chars = list(answer)
                    if len(set(chars)) != len(chars):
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
    elif options and not options_from_list:
        # 仅 dict 形态报题型/选项不匹配：Q124 前的既有行为如此（list 在
        # 旧实现里根本读不出来），本整改不扩大报告面 —— list 形态选项
        # 挂在非选择题上是否算问题，属 question_integrity 的职责范围。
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
        # Q133：finish 传入的 summary 原样保存并回显（此前只落库不回显，
        # 调用方无法确认服务端是否采用）。
        "summary": dict(run.summary) if isinstance(run.summary, dict) else None,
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


def withdraw_proposal(
    db: Session, *, run_id: object, token_id: int | None, item_id: object
) -> dict[str, object]:
    """§10.2 withdraw_audit_proposal：Agent 撤回自己运行中提交的待审候选。

    仅允许撤回 pending 候选；物理删除条目（citations 外键 CASCADE），
    不触碰题目、不保留已审结记录（已审结的撤回必须走管理员驳回）。
    """

    run = _own_run(db, run_id, token_id)
    try:
        iid = int(item_id)
    except (TypeError, ValueError) as exc:
        raise ToolInputError("INVALID_INPUT", f"item_id 必须是整数，收到 {item_id!r}") from exc
    item = db.get(AiProposalItem, iid)
    if item is None or int(item.run_id) != int(run.id):
        raise ToolInputError("PROPOSAL_NOT_FOUND", f"候选不存在或不属于该运行：{iid}")
    if item.status != "pending":
        raise ToolInputError("PROPOSAL_NOT_PENDING", "只能撤回待审候选")
    db.delete(item)
    db.commit()
    return {"ok": True, "item_id": iid, "run_id": int(run.id)}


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
#: Q126：`options` 写入侧同时接受 dict（{"A": ...} 内部契约）与 list
#: （现网存储形态，字符串数组）—— list 在校验视图层按下标映射为字母
#: 键（`_options_view`），落库保持提交形态，读取侧（get_audit_page）
#: 恒返回题库存储形态（现网为 list）。
_AFTER_FIELD_TYPES: dict[str, object] = {
    "content": str,
    "options": (dict, list),
    "answer": str,
    "explanation": str,
    "tags": list,
}


def _type_label(expected: object) -> str:
    """类型/类型元组的可读名（错误信息用）。"""

    if isinstance(expected, tuple):
        return " 或 ".join(t.__name__ for t in expected)
    return expected.__name__  # type: ignore[attr-defined]

#: Q115：修改这些字段就改变了题目的**事实含义** —— 候选必须携带支撑
#: 新内容的 citation 作为同源证据。标签（tags）是纯展示字段，无引用的
#: 格式/结构/语言候选仍可修改（Q113 保留的语义，由管理员 diff 复核）。
EVIDENCE_REQUIRED_FIELDS: tuple[str, ...] = ("answer", "explanation", "options")


def _changed_evidence_fields(question: Question, after: dict) -> list[str]:
    """Q115/Q116/Q121：载荷中**实际改变**、且必须携带同源证据的字段。

    - `answer` / `explanation` / `options`：after 值与当前题目值不等即
      变更（值相等视为未变，Q115）。
    - `content`：题干是**潜在事实字段**（Q116）——全文可能写着考点与答案
      所依据的事实，"只改格式"的候选类型标签证明不了这一点。Q117-Q120
      曾按"安全变换白名单"放行宽度折叠/空白/句读装饰，第二十四轮审计
      Q121 证明字符邻居区分不了排版与**被考察字面量**（引号内的
      `好。`→`好`、`a b`→`ab`、全角 `Ａ`→`A` 都改变了题目要问的
      对象）；Q121 起白名单整体移除 —— 题干任何改写都是证据变更，
      与证据字段同等要求 citation。

    提交侧（`_validate_item`）与审批侧（`decide_proposal` 对 accept /
    accept_edited 的最终载荷）共用本判定，两端不会漂移。
    """

    changed: list[str] = []
    for key in EVIDENCE_REQUIRED_FIELDS:
        if key not in after:
            continue
        current = getattr(question, key)
        incoming = after[key]
        if key == "options":
            # Q136：dict 与 list 是同一组选项的两种形态；形态差异本身
            # 不算内容变更（否则 dict→list 的规范化会凭空要求 citation）。
            current_formal = _formal_options(current)
            incoming_formal = _formal_options(incoming)
            if (
                current_formal is not None
                and incoming_formal is not None
                and current_formal == incoming_formal
            ):
                continue
        if key == "answer" and getattr(question, "type", None) == "judge":
            # Q152：判断题 `对/错` 与存储口径 `正确/错误` 语义相同，不能算证据变更，
            # 否则工具描述诱导的等价写法会凭空触发引用要求。
            from app.services.answers import normalize_judge
            left, right = normalize_judge(current), normalize_judge(incoming)
            if left is not None and left == right:
                continue
        if current != incoming:
            changed.append(key)
    content = after.get("content")
    if isinstance(content, str) and content != question.content:
        changed.insert(0, "content")
    return changed


def _after_structure_issues(after: dict) -> list[dict]:
    """Q85：容器字段的**嵌套结构**校验（顶层类型之外的第二道闸）。

    顶层类型检查挡不住 `{"tags": [1, "x"]}` 或
    `{"options": {"A": {"nested": "x"}}}` —— 容器类型对但元素形状错，
    P5 直接接受会把混合类型写进正式题（`base_question_hash` 对 tags
    做 `sorted()` 也会炸）。与 `rule_issues` 的读取 schema 对齐：
    options 的键是非空字符串、值是字符串；tags 的每个元素是字符串。
    Q126：options 写入侧同时接受 dict 与 list —— list 的每个元素必须
    是字符串（空元素不在这里拦，交给确定性规则按 index→字母定位报
    `OPTION_EMPTY`），落库保持提交形态。validate 与 submit 共用
    `_validate_item`，这里天然两层同源。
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
    elif isinstance(options, list):
        for no, value in enumerate(options):
            if not isinstance(value, str):
                issues.append(
                    {
                        "code": "AFTER_FIELD_STRUCTURE_INVALID",
                        "message": f"candidate.after.options[{no}] 的选项值"
                        f"必须是字符串（list 形态按下标映射为 A/B/C… 字母键），"
                        f"收到 {type(value).__name__}",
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


# ---------------------------------------------------------------- 引用相关性（Q125）

#: 相关性判定的最低素材门槛：任一侧可比较片段少于该值时不判定 ——
#: 比较素材不足时"零重叠"没有意义，保守放行（宁漏过、不误杀）。
_RELEVANCE_MIN_FRAGMENTS = 3

#: 可比较片段的字符范围：CJK 统一表意文字（含扩展 A/兼容区）与 ASCII
#: 字母数字。其余字符（标点/空白/符号）只当分隔符。
_RELEVANCE_RUN = re.compile(r"[0-9a-z]+|[\u3400-\u9fff\uf900-\ufaff]+")

#: 英文虚词（功能词）集合：只连接句子结构、不承载内容证据。ASCII 片段
#: 命中即**不计入**内容片段 —— 否则两侧都出现的 `the`/`is`/`of` 会把
#: 「零重叠」伪造成「有交集」，英文×英文的无关引用反而拦不住（Q125
#: 复验补充）。CJK 侧不加停用词：双字 bigram 的粒度已天然稀释
#: 「的是/一个」这类高频组合，且中文虚词与实词边界远比英文模糊。
_RELEVANCE_EN_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "did", "do",
    "does", "for", "from", "had", "has", "have", "in", "is", "it", "not",
    "of", "on", "or", "that", "the", "these", "this", "those", "to", "was",
    "were", "with",
})

#: 脚本一致性门控（Q125 复验补充）的 CJK 扫描：NFKC 后判断文本是否含
#: CJK 统一表意文字。
_CJK_SCAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")


def _contains_cjk(text: str) -> bool:
    """文本（NFKC 后）是否含 CJK 统一表意文字（脚本门控用）。"""

    return _CJK_SCAN.search(unicodedata.normalize("NFKC", text or "")) is not None


def _relevance_fragments(text: str) -> frozenset[str]:
    """把文本切成可机械比较的「内容片段」集合（Q125 相关性判据）。

    - CJK 连续段取字符 bigram：单字太泛（「的是」「是北」级别的公共字
      会把无关文本判成相关），只取双字组合；
    - ASCII 字母数字连续段（NFKC + casefold 后）整段作为一个片段，
      长度 1 的单字符不取（`5`/`B` 这类单字符不构成主题证据）；英文
      虚词（`_RELEVANCE_EN_STOPWORDS`）同样不取 —— 它们只连接句子
      结构，两侧都出现不构成「同域」证据；
    - 标点/空白只是分隔符，`℃` 经 NFKC 折叠后并入相邻字母数字段。
    """

    normalized = unicodedata.normalize("NFKC", text or "").casefold()
    fragments: set[str] = set()
    for run in _RELEVANCE_RUN.findall(normalized):
        if run[0].isascii():
            if len(run) >= 2 and run not in _RELEVANCE_EN_STOPWORDS:
                fragments.add(run)
        elif len(run) >= 2:
            fragments.update(f"{a}{b}" for a, b in zip(run, run[1:]))
    return frozenset(fragments)


def evidence_subject_text(question: Question, after: dict | None = None) -> str:
    """Q125：引用相关性判定的**主题文本**（提交与审批两层同源）。

    取「应用 after 之后」的题目全文（题干 + 答案 + 解析 + 选项文本 +
    标签）：被改字段的新值天然在其中；答案类改动（新答案本身没有多少
    可比较文本）仍以题干为比较基准。提交侧传 `candidate.after`，审批侧
    （含 `accept_edited`）传最终载荷 —— 两层的比较基准完全一致。
    """

    applied = _apply_after(question, after or {})
    parts: list[str] = [
        str(applied.content or ""),
        str(applied.answer or ""),
        str(applied.explanation or ""),
        *(str(tag) for tag in (applied.tags or [])),
    ]
    options = applied.options
    if isinstance(options, dict):
        parts.extend(str(value) for value in options.values())
    elif isinstance(options, list):
        parts.extend(str(value) for value in options)
    return "\n".join(part for part in parts if part)


def citation_relevance_issue(
    subject_text: str, evidence_texts: tuple[str, ...] | list[str]
) -> dict | None:
    """Q125：引用与题目的最低相关性判据（提交与审批两层共用同一函数，
    与 `_excerpt_issue` 同一共享模式）。

    判据（机械、保守 —— 只拦「明显无关」）：主题文本与引用摘录及其
    chunk 正文的内容片段**完全零重叠**（既无共享 CJK bigram、也无共享
    字母数字段）即判为无关，返回 ``CITATION_IRRELEVANT``；任一侧可比较
    片段少于 `_RELEVANCE_MIN_FRAGMENTS` 时不判定。

    **脚本一致性门控**（Q125 复验补充）：主题文本与全部证据文本分属
    不同书写系统时（一方含 CJK、另一方完全不含 CJK，按 NFKC 后扫描
    判定），词面片段跨脚本不可比 —— 典型如中文题干/指令引用英文原文
    （英语阅读、翻译类题目的常见形态）。此时**跳过判定**（保守放行），
    与「宁漏过、不误杀」的既定取向一致；同脚本场景（中文×中文、
    英文×英文）照常判定，Q125 的拦截能力不变。同脚本英文另做**虚词
    过滤**（`_RELEVANCE_EN_STOPWORDS`）：`the`/`is`/`of` 等只连接句子
    结构、不算内容证据，命中即不计入片段 —— 否则两侧共享一个 `the`
    就会把无关引用误判为相关；中文侧不加停用词，双字 bigram 已天然
    稀释高频虚词组合。

    摘录与 chunk 正文取**并集**比较是有意的保守设计：摘录只是正文的
    截取窗口，窗口用词可能与题干不同（改写句/定义句），证据归属是整个
    chunk；只有「摘录与其正文对题目都零重叠」才拒绝。这挡住的是
    Q125 的「张冠李戴」（地理摘录给生物题背书），**不**试图判定语义
    支撑关系 —— 逐字正确且同域弱相关的引用仍会放行，由人工审核把关。
    """

    # 脚本一致性门控：跨书写系统（一方含 CJK、另一方完全不含）跳过
    # 判定 —— 词面 bigram 跨脚本不可比，拒绝只会制造误伤。
    subject_cjk = _contains_cjk(subject_text)
    evidence_cjk = any(_contains_cjk(text) for text in evidence_texts)
    if subject_cjk != evidence_cjk:
        return None
    subject = _relevance_fragments(subject_text)
    evidence: set[str] = set()
    for evidence_text in evidence_texts:
        evidence |= _relevance_fragments(evidence_text)
    if len(subject) < _RELEVANCE_MIN_FRAGMENTS or len(evidence) < _RELEVANCE_MIN_FRAGMENTS:
        return None
    if subject & evidence:
        return None
    return {
        "code": "CITATION_IRRELEVANT",
        "message": (
            "引用与题目明显无关：被改内容/题干与引用摘录及其原文块"
            "没有任何共享词片段。引用只证明原文存在，不证明支持结论 —— "
            "请检索并引用与被改字段语义相关的原文，或改为只修改 tags "
            "的无引用候选"
        ),
    }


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
                    f"candidate.after.{key} 的类型应为 {_type_label(expected)}，"
                    f"收到 {type(value).__name__}",
                )
        # Q85：容器元素的嵌套结构（options 键/值、tags 元素类型）——
        # 顶层类型对但嵌套值错同样拒绝，嵌套载荷进不了暂存区。
        for issue in _after_structure_issues(item.after_payload):
            errors.append(issue)
        formal_error: dict | None = None
        if not errors and item.kind != "suspected_issue":
            # Q136：选项字母与 dict 选项只是**输入形式** —— 暂存前就规范化为
            # 主系统正式契约（options 文本数组 + answer 选项原文/JSON 数组），
            # 审批、diff 展示与实际写入看到的是同一个载荷。
            try:
                item.after_payload = formal_choice_payload(
                    question, item.after_payload
                )
            except ToolInputError as exc:
                # 规范化失败仍继续跑确定性规则：让"非法答案"同时带上规则
                # 层的定位信息（AFTER_RULE_VIOLATION），再补正式契约错误。
                formal_error = {"code": exc.code, "message": str(exc)}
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
        if formal_error is not None:
            errors.append(formal_error)
        server_before = {
            "type": question.type,
            "content": question.content,
            "options": question.options,
            "answer": question.answer,
            "explanation": question.explanation,
            "tags": list(question.tags) if question.tags else [],
            "base_question_hash": current_hash,
        }
        # Q115/Q116/Q121：无引用候选不得改变证据字段（answer/explanation/
        # options，以及 content 的**任何**改写）——"格式修正"外壳下改答案或
        # 改题干事实会绕过引用强制：Q113 的空引用早退保留原集合，页面就把
        # 支持旧内容的来源显示成新内容的依据（第十八轮审计改答案、第十九轮
        # 审计改题干考点、第二十/二十一轮审计删表达式符号、第二十四轮审计
        # Q121 改引号内字面量各复现一次）。证据变更一律要求本次候选携带
        # citation，审批侧（含编辑后接受）按同一判定复拦。
        if item.kind != "suspected_issue" and not item.citations:
            changed = _changed_evidence_fields(question, item.after_payload)
            if changed:
                err(
                    "CITATION_REQUIRED_FOR_EVIDENCE",
                    f"candidate.after 修改了证据字段 {changed}，必须携带支撑"
                    "新内容的 citation；无引用的候选只能修改 tags（题干与"
                    "其他内容字段的改正需携带匹配新内容的原文引用）。"
                    "无原文题库的 explanation 一律不可修改，纯空白修正"
                    "同样被拒 —— 这类需求请由管理员在题目编辑页人工处理",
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
    # Q125：相关性判定的主题文本（应用 after 之后的题目全文）在循环外
    # 算一次；与 `_excerpt_issue` 同一共享模式，提交与审批两层同源。
    subject_text = evidence_subject_text(question, item.after_payload)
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
            continue
        # Q125：摘录逐字正确但与题目明显无关（张冠李戴）同样进不了
        # 暂存区 —— 检查点在改题/写引用之前 ⇒ 拒绝零部分写入。
        relevance = citation_relevance_issue(
            subject_text, (citation["excerpt"] or "", chunk.content)
        )
        if relevance is not None:
            errors.append(relevance)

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
        # Q136：规范化后的载荷（提交时已落正式契约；这里回显同一份内容，
        # 调用方不需要自己把字母翻译成选项原文）。
        "after": item.after_payload,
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
                    # Q123（第二十六轮审计）：快照必须从**实际正文**现场取
                    # 逐字哈希并记算法身份，绝不复制 chunk 行上的历史口径值
                    # （旧规范化摘要在"刷新后新正文 == 旧正文的规范化结果"
                    # 时与新逐字哈希同值，复制会把弱快照带进新候选）。
                    chunk_content_hash=(
                        content_hash_of(chunk_row.content)
                        if chunk_row is not None
                        else None
                    ),
                    chunk_content_hash_algo=(
                        LITERAL_HASH_ALGO if chunk_row is not None else None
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
