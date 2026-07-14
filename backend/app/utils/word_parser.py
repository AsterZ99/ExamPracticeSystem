import io
import json
import re
from typing import Any

from docx import Document

TYPE_ALIASES = {
    "单选题": "single", "单选": "single", "单项选择": "single",
    "多选题": "multiple", "多选": "multiple", "多项选择": "multiple",
    "判断题": "judge", "判断": "judge",
    "填空题": "fill", "填空": "fill",
    "简答题": "essay", "简答": "essay",
}

OPTION_RE = re.compile(r"^([A-Za-d])[.、）)\s]")
NUMBER_RE = re.compile(r"^(\d+|[一二三四五六七八九十]+)[.、）\s]")
ANSWER_MARKERS = re.compile(r"((?:参考|正确|标准|参考)?答案|answer)[：:]\s*(.*)", re.IGNORECASE)
EXPLANATION_MARKERS = re.compile(r"(解析|解释|说明|讲解|分析)[：:]\s*(.*)")
TYPE_MARKERS = re.compile(r"(题型|类型|题目类型)[：:]\s*(.*)", re.IGNORECASE)
JUDGE_KEYWORDS = re.compile(r"判断[题]?|对错|√|×|正确|错误")
JUDGE_ANSWER_SET = {"正确", "错误", "对", "错", "√", "×", "✔", "✓", "✗", "✘", "X", "x"}
JUDGE_POSITIVE = {"√", "✔", "✓", "对", "正确"}
JUDGE_NEGATIVE = {"×", "✗", "✘", "X", "x", "错", "错误"}
FILL_KEYWORDS = re.compile(r"填空|____|___|__|_+")
INLINE_ANSWER_RE = re.compile(r"[（(](?:答案|参考答案|正确答案)[：:]\s*([^)）]+)[)）]")
INLINE_LETTER_ANSWER_RE = re.compile(r"[（(]([A-Da-d]+)[）)]$")  # 匹配 (A) 或 (AB) 在末尾
CONTENT_END_ANSWER_RE = re.compile(r"[？?]([A-Da-d]+)$")  # 匹配 ?AB 在末尾

# 紧凑型选项：A北京B广州C上海D深圳  /  A.北京B.广州C.上海D.深圳
COMPACT_OPTIONS_RE = re.compile(r"([A-Za-d])(?:[.、）):\s】])?(.*?)(?=[A-Za-d]|$)")

def _extract_compact_options(text: str) -> tuple[list[str], int] | None:
    """Try to extract options from compact format like 'A北京B广州C上海D深圳'.
    Returns (options_list, start_position) if a consecutive A-B-C... sequence of ≥2 items is found.
    Supports both uppercase A-Z and lowercase a-d, normalizes to uppercase."""
    matches = list(COMPACT_OPTIONS_RE.finditer(text))
    if len(matches) < 2:
        return None
    # Find the longest consecutive letter sequence (A, B, C...)
    best_start = 0
    best_len = 0
    i = 0
    while i < len(matches):
        expected = ord("A")
        j = i
        while j < len(matches) and ord(matches[j].group(1).upper()) == expected:
            expected += 1
            j += 1
        length = j - i
        if length >= 2 and length > best_len:
            best_len = length
            best_start = i
        i = max(j, i + 1)
    if best_len < 2:
        return None
    best_matches = matches[best_start:best_start + best_len]
    return ([m.group(2).strip() for m in best_matches], best_matches[0].start())


SECTION_HEADER_RE = re.compile(
    r"^[一二三四五六七八九十]+[.、）]?\s*"
    r"(?:单选|多选|判断|填空|简答|名词解释|计算|论述|综合|问答|编程|设计|应用|分析|案例)?"
    r"[题]?\s*[（(]"
)
SECTION_HEADER_SHORT_RE = re.compile(
    r"^(?:一|二|三|四|五|六|七|八|九|十)[.、）]"
    r"|[\(（][^)）]*分[^)）]*[）\)]"
    r"|总分|满分|考试时间|得分|姓名|班级|学号"
)
INSTRUCTION_RE = re.compile(r"考试时间|满分|得分|姓名|班级|学号|注意事项|说明")


def parse_word(file_bytes: bytes, default_type: str | None = None) -> dict[str, Any]:
    """Parse a .docx file and return structured question rows.
    
    Args:
        file_bytes: Raw .docx file content.
        default_type: Optional hint to override/set question type for all rows.
            If None, type is auto-detected per row.
    """
    doc = Document(io.BytesIO(file_bytes))

    paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
    tables_raw = []
    for table in doc.tables:
        table_data = []
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                table_data.append(cells)
        if table_data:
            tables_raw.append(table_data)

    # Parse tables
    table_rows: list[dict[str, Any]] = []
    for table_data in tables_raw:
        table_rows.extend(_extract_from_table(table_data, default_type))

    # Parse paragraphs
    para_rows, unparsed = _extract_from_paragraphs(paragraphs, default_type)

    # Filter out obvious non-question rows from paragraph extraction
    filtered_para = []
    for r in para_rows:
        content = r.get("content", "")
        if SECTION_HEADER_RE.match(content):
            continue
        if SECTION_HEADER_SHORT_RE.search(content):
            continue
        if INSTRUCTION_RE.search(content):
            continue
        if len(content) < 2:
            continue
        has_answer = bool(r.get("answer"))
        has_options = bool(r.get("options"))
        if not has_answer and not has_options:
            if len(content) < 10:
                continue
            if not any(m in content for m in ("?", "？", "。", "____", "___")):
                continue
        filtered_para.append(r)

    all_rows = table_rows + filtered_para
    if all_rows:
        return {"rows": all_rows, "unparsed": unparsed}

    # Fallback: return all text as unparsed
    return {"rows": [], "unparsed": [p for p in paragraphs]}


# ── Table extraction ──────────────────────────────────────────────

TABLE_FIELD_MAP = {
    "type": "type", "题型": "type", "题目类型": "type", "类型": "type",
    "content": "content", "题干": "content", "题目": "content", "题目内容": "content",
    "问题": "content", "question": "content",
    "options": "options", "选项": "options",
    "answer": "answer", "答案": "answer", "参考答案": "answer", "正确答案": "answer",
    "explanation": "explanation", "解析": "explanation", "解释": "explanation",
    "tags": "tags", "标签": "tags", "tag": "tags", "来源": "source",
}


def _detect_table_headers(header_row: list[str]) -> dict[str, str] | None:
    mapping: dict[str, str] = {}
    for cell in header_row:
        key = cell.strip().lower()
        if key in TABLE_FIELD_MAP:
            target = TABLE_FIELD_MAP[key]
            mapping[key] = target
        elif key in ("选项a", "选项A", "option_a"):
            mapping[key] = "option_a"
        elif key in ("选项b", "选项B", "option_b"):
            mapping[key] = "option_b"
        elif key in ("选项c", "选项C", "option_c"):
            mapping[key] = "option_c"
        elif key in ("选项d", "选项D", "option_d"):
            mapping[key] = "option_d"
    return mapping if len(mapping) >= 2 else None


def _extract_from_table(table_data: list[list[str]], default_type: str | None = None) -> list[dict[str, Any]]:
    # Try to detect header row
    header_map = _detect_table_headers(table_data[0])
    start_idx = 0
    if header_map:
        start_idx = 1
    else:
        # Try second row
        if len(table_data) > 1:
            header_map = _detect_table_headers(table_data[1])
            if header_map:
                start_idx = 2

    if header_map:
        header_row = table_data[start_idx - 1]
        rows = []
        for row in table_data[start_idx:]:
            if not any(row):
                continue
            parsed: dict[str, Any] = {}
            for idx, cell in enumerate(row):
                if idx < len(header_row):
                    col_name = header_row[idx].strip().lower()
                    if col_name in header_map:
                        target = header_map[col_name]
                        parsed[target] = cell
            if parsed.get("content"):
                _infer_and_normalize(parsed, default_type)
                rows.append(parsed)
        return rows

    # No header detected: assume first column is content, last is answer
    rows = []
    for row in table_data:
        if not row or not row[0]:
            continue
        parsed: dict[str, Any] = {"content": row[0]}
        if len(row) > 1:
            parsed["answer"] = row[-1]
        if len(row) > 2:
            opts = row[1:-1]
            if opts:
                parsed["options"] = json.dumps(opts, ensure_ascii=False)
        _infer_and_normalize(parsed, default_type)
        rows.append(parsed)
    return rows


# ── Paragraph extraction ──────────────────────────────────────────

def _extract_from_paragraphs(paragraphs: list[str], default_type: str | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    # First pass: try key-value blocks (blank-line separated)
    blocks = _split_blocks(paragraphs)
    kv_rows, remaining = _try_kv_blocks(blocks, default_type)
    if kv_rows:
        return kv_rows, remaining

    # Second pass: numbered list extraction
    return _try_numbered_list(paragraphs, default_type)


def _split_blocks(paragraphs: list[str]) -> list[list[str]]:
    blocks: list[list[str]] = []
    current: list[str] = []
    for p in paragraphs:
        if not p.strip():
            if current:
                blocks.append(current)
                current = []
        else:
            current.append(p.strip())
    if current:
        blocks.append(current)
    return blocks


def _try_kv_blocks(blocks: list[list[str]], default_type: str | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    rows: list[dict[str, Any]] = []
    remaining: list[str] = []
    for block in blocks:
        row: dict[str, str] = {}
        for line in block:
            line = line.strip()
            if not line:
                continue
            if "=" in line:
                k, _, v = line.partition("=")
            elif "：" in line:
                k, _, v = line.partition("：")
            elif ":" in line:
                k, _, v = line.partition(":")
            else:
                continue
            row[k.strip().lower()] = v.strip()
        if row.get("type") and row.get("content"):
            _infer_and_normalize(row, default_type)
            if "confidence" not in row:
                row["confidence"] = "high"
            rows.append(row)
        elif row.get("content") or row.get("题目") or row.get("题干"):
            # Partial match
            r: dict[str, Any] = {}
            for k, v in row.items():
                target = TABLE_FIELD_MAP.get(k.lower())
                if target:
                    r[target] = v
            if "content" in r:
                _infer_and_normalize(r, default_type)
                rows.append(r)
            else:
                remaining.extend(block)
        else:
            remaining.extend(block)
    return rows, remaining


def _try_numbered_list(paragraphs: list[str], default_type: str | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    # Merge consecutive non-option lines into blocks
    blocks: list[list[str]] = []
    current: list[str] = []
    for p in paragraphs:
        stripped = p.strip()
        if not stripped:
            if current:
                blocks.append(current)
                current = []
            continue

        # Detect option lines (A. B. C. D.) to keep grouped
        if current and OPTION_RE.match(stripped):
            current.append(stripped)
        elif NUMBER_RE.match(stripped):
            if current:
                blocks.append(current)
            current = [stripped]
        else:
            current.append(stripped)
    if current:
        blocks.append(current)

    rows: list[dict[str, Any]] = []
    unparsed: list[str] = []
    for block in blocks:
        row = _parse_question_block(block, default_type)
        if row:
            rows.append(row)
        else:
            unparsed.extend(block)
    return rows, unparsed


def _parse_question_block(block: list[str], default_type: str | None = None) -> dict[str, Any] | None:
    if not block:
        return None

    text = "\n".join(block)
    row: dict[str, Any] = {}
    confidence = 0

    # Check for type marker
    type_match = TYPE_MARKERS.search(text)
    if type_match:
        raw_type = type_match.group(2).strip()
        normalized = TYPE_ALIASES.get(raw_type, raw_type)
        row["type"] = normalized
        confidence += 1
    elif default_type:
        row["type"] = default_type

    # Check for answer
    answer_match = ANSWER_MARKERS.search(text)
    if answer_match:
        row["answer"] = answer_match.group(2).strip()
        confidence += 1

    # Check for explanation
    expl_match = EXPLANATION_MARKERS.search(text)
    if expl_match:
        row["explanation"] = expl_match.group(2).strip()

    # Try inline answer in the first line
    if "answer" not in row:
        first_line = block[0] if block else ""
        inline = INLINE_ANSWER_RE.search(first_line)
        if inline:
            row["answer"] = inline.group(1).strip()
            row["content"] = INLINE_ANSWER_RE.sub("", first_line).strip()
            confidence += 1

    # Extract content and options
    first_line = block[0] if block else ""
    number_match = NUMBER_RE.match(first_line)

    if number_match:
        content_start = number_match.end()
    else:
        content_start = 0

    # If content already set by inline answer, skip content extraction
    if "content" not in row:
        row["content"] = first_line[content_start:].strip()

    # Extract options — try standard per-line format first
    option_lines = []
    for line in block[1:]:
        m = OPTION_RE.match(line.strip())
        if m:
            option_lines.append(line.strip())

    option_texts = []
    for ol in option_lines:
        m = OPTION_RE.match(ol)
        if m:
            opt_text = ol[m.end():].strip()
            option_texts.append(opt_text)

    # Fallback: compact format "A北京B广州C上海D深圳" on subsequent lines
    if not option_texts:
        rest_lines = [line.strip() for line in block[1:] if line.strip()]
        for rest_line in rest_lines:
            result = _extract_compact_options(rest_line)
            if result:
                option_texts, _ = result
                break

    # Fallback: compact format embedded in the content line itself
    if not option_texts:
        result = _extract_compact_options(row.get("content", ""))
        if result:
            compact_opts, seq_start = result
            # Only strip from content if option sequence starts past 30% (avoids stripping question text)
            content = row.get("content", "")
            if seq_start >= len(content) * 0.3:
                option_texts = compact_opts
                row["content"] = content[:seq_start].strip()

    if option_texts:
        row["options"] = json.dumps(option_texts, ensure_ascii=False)
        confidence += 1

    # Try to extract content from option+answer lines if content still missing
    if not row.get("content") and option_lines:
        for line in block:
            stripped = line.strip()
            if not stripped:
                continue
            if OPTION_RE.match(stripped):
                continue
            if ANSWER_MARKERS.match(stripped):
                continue
            if EXPLANATION_MARKERS.match(stripped):
                continue
            if TYPE_MARKERS.match(stripped):
                continue
            if not row.get("content"):
                row["content"] = stripped

    if not row.get("content"):
        return None

    # Detect inline letter answer in content
    if "answer" not in row:
        content = row.get("content", "")
        # 1. Explicit parens: "内容（A）" or "内容（AB）"
        m = INLINE_LETTER_ANSWER_RE.search(content)
        if m:
            row["answer"] = m.group(1).strip()
            row["content"] = INLINE_LETTER_ANSWER_RE.sub("", content).strip()
            row["_letter_answer"] = True
            confidence += 1
        # 2. Question-mark separator: "内容？A" or "内容？AB"
        elif CONTENT_END_ANSWER_RE.search(content):
            m = CONTENT_END_ANSWER_RE.search(content)
            row["answer"] = m.group(1).strip()
            row["content"] = CONTENT_END_ANSWER_RE.sub("", content).strip()
            row["_letter_answer"] = True
            confidence += 1
        # 3. Broader trailing patterns (only when options exist to avoid false positives):
        #    "内容）。A", "内容。A", "内容、A", "内容，A", "内容 A"
        elif option_texts:
            m = re.search(r"[）\)]?[。，、,.．]?\s*([A-Fa-f])\s*$", content)
            if m:
                row["answer"] = m.group(1).strip()
                row["content"] = re.sub(r"[）\)]?[。，、,.．]?\s*[A-Fa-f]\s*$", "", content).strip()
                row["_letter_answer"] = True
                confidence += 1

    _infer_and_normalize(row, default_type)

    # Assign confidence
    if "confidence" not in row:
        has_type = row.get("type") in ("single", "multiple", "judge", "fill", "essay")
        has_answer = bool(row.get("answer"))
        has_options = bool(row.get("options"))
        total = sum([has_type, has_answer, has_options])
        if total >= 2:
            row["confidence"] = "high"
        elif total >= 1:
            row["confidence"] = "medium"
        else:
            row["confidence"] = "low"

    return row


def _infer_and_normalize(row: dict[str, Any], default_type: str | None = None) -> None:
    content = row.get("content", "")
    answer = (row.get("answer") or "").strip()
    options = row.get("options")

    # Strip answer and re-assign
    if answer != row.get("answer"):
        row["answer"] = answer

    # Apply user-specified default_type as hint (but not if a marker was already found)
    if default_type and not row.get("type"):
        row["type"] = default_type

    # Infer type from content/options/answer
    if not row.get("type"):
        if options:
            if re.match(r"^\[.*\]$", str(answer)) or "、" in str(answer) or "," in str(answer):
                row["type"] = "multiple"
            else:
                row["type"] = "single"
        elif JUDGE_KEYWORDS.search(content):
            row["type"] = "judge"
        elif FILL_KEYWORDS.search(content):
            row["type"] = "fill"
        else:
            row["type"] = "essay"

    # Aggressive judge answer detection: if answer matches judge patterns, always set type and normalize
    if answer and answer in JUDGE_ANSWER_SET:
        row["type"] = "judge"
        if answer in JUDGE_POSITIVE:
            row["answer"] = "正确"
        elif answer in JUDGE_NEGATIVE:
            row["answer"] = "错误"

    # Also normalize if type is judge (catches multi-word answers like " 正确 " after strip)
    if row.get("type") == "judge" and answer:
        if answer in JUDGE_POSITIVE:
            row["answer"] = "正确"
        elif answer in JUDGE_NEGATIVE:
            row["answer"] = "错误"

    # Convert letter answer (A/B/C/D) to actual option content
    if row.get("_letter_answer") and options and row.get("type") in ("single", "multiple"):
        letter = row["answer"]
        if re.match(r"^[A-Da-d]+$", letter):
            parsed_opts: list[str] = []
            if isinstance(options, str):
                try:
                    parsed_opts = json.loads(options)
                except json.JSONDecodeError:
                    return
            elif isinstance(options, list):
                parsed_opts = options
            if not parsed_opts:
                return
            if row["type"] == "single":
                idx = ord(letter.upper()) - ord("A")
                if 0 <= idx < len(parsed_opts):
                    row["answer"] = parsed_opts[idx]
            else:  # multiple — each letter maps to an option
                converted = []
                for ch in letter.upper():
                    idx = ord(ch) - ord("A")
                    if 0 <= idx < len(parsed_opts):
                        converted.append(parsed_opts[idx])
                if converted:
                    row["answer"] = json.dumps(converted, ensure_ascii=False)
        del row["_letter_answer"]


def reparse_single_question(
    content: str,
    options_text: str | None = None,
    answer: str | None = None,
    default_type: str | None = None,
) -> dict[str, Any]:
    """Re-parse a single question's content and return updated fields.
    
    Used when a user manually edits the content/options in the frontend
    and clicks "re-parse" to re-extract options, re-detect type, and normalize answer.
    
    Returns a dict with keys: type, content, options, optionsText, answer, confidence.
    """
    row: dict[str, Any] = {
        "content": content.strip(),
    }
    if default_type:
        row["type"] = default_type
    if answer:
        row["answer"] = answer.strip()

    # Try to extract options from options_text (newline-separated)
    option_texts: list[str] = []
    if options_text and options_text.strip():
        lines = [l.strip() for l in options_text.split("\n") if l.strip()]
        if lines:
            option_texts = lines
    else:
        # Try compact format from content
        result = _extract_compact_options(content)
        if result:
            option_texts, seq_start = result
            row["content"] = content[:seq_start].strip()

    if option_texts:
        row["options"] = json.dumps(option_texts, ensure_ascii=False)
        row["optionsText"] = "\n".join(option_texts)
    else:
        row["optionsText"] = ""

    # Run normalization pipeline
    _infer_and_normalize(row, default_type)

    # Assign confidence
    has_type = row.get("type") in ("single", "multiple", "judge", "fill", "essay")
    has_answer = bool(row.get("answer"))
    has_options = bool(row.get("options"))
    total = sum([has_type, has_answer, has_options])
    if total >= 2:
        row["confidence"] = "high"
    elif total >= 1:
        row["confidence"] = "medium"
    else:
        row["confidence"] = "low"

    return row
