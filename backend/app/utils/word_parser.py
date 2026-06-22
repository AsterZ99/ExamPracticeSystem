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

OPTION_RE = re.compile(r"^([A-Z])[.、）)\s]")
NUMBER_RE = re.compile(r"^(\d+|[一二三四五六七八九十]+)[.、）\s]")
ANSWER_MARKERS = re.compile(r"((?:参考|正确|标准|参考)?答案|answer)[：:]\s*(.*)", re.IGNORECASE)
EXPLANATION_MARKERS = re.compile(r"(解析|解释|说明|讲解|分析)[：:]\s*(.*)")
TYPE_MARKERS = re.compile(r"(题型|类型|题目类型)[：:]\s*(.*)", re.IGNORECASE)
JUDGE_KEYWORDS = re.compile(r"判断[题]?|对错|√|×|正确|错误")
FILL_KEYWORDS = re.compile(r"填空|____|___|__|_+")
INLINE_ANSWER_RE = re.compile(r"[（(](?:答案|参考答案|正确答案)[：:]\s*([^)）]+)[)）]")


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


def parse_word(file_bytes: bytes) -> dict[str, Any]:
    """Parse a .docx file and return structured question rows."""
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
        table_rows.extend(_extract_from_table(table_data))

    # Parse paragraphs
    para_rows, unparsed = _extract_from_paragraphs(paragraphs)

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


def _extract_from_table(table_data: list[list[str]]) -> list[dict[str, Any]]:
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
                _infer_and_normalize(parsed)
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
        _infer_and_normalize(parsed)
        rows.append(parsed)
    return rows


# ── Paragraph extraction ──────────────────────────────────────────

def _extract_from_paragraphs(paragraphs: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    # First pass: try key-value blocks (blank-line separated)
    blocks = _split_blocks(paragraphs)
    kv_rows, remaining = _try_kv_blocks(blocks)
    if kv_rows:
        return kv_rows, remaining

    # Second pass: numbered list extraction
    return _try_numbered_list(paragraphs)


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


def _try_kv_blocks(blocks: list[list[str]]) -> tuple[list[dict[str, Any]], list[str]]:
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
            _infer_and_normalize(row)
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
                _infer_and_normalize(r)
                rows.append(r)
            else:
                remaining.extend(block)
        else:
            remaining.extend(block)
    return rows, remaining


def _try_numbered_list(paragraphs: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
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
        row = _parse_question_block(block)
        if row:
            rows.append(row)
        else:
            unparsed.extend(block)
    return rows, unparsed


def _parse_question_block(block: list[str]) -> dict[str, Any] | None:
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

    # Extract options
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

    _infer_and_normalize(row)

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


def _infer_and_normalize(row: dict[str, Any]) -> None:
    content = row.get("content", "")
    answer = row.get("answer", "")
    options = row.get("options")

    # Infer type from content/options/answer
    if not row.get("type"):
        if options:
            if re.match(r"^\[.*\]$", str(answer)) or "、" in str(answer) or "," in str(answer):
                row["type"] = "multiple"
            else:
                row["type"] = "single"
        elif JUDGE_KEYWORDS.search(content) or answer in ("正确", "错误", "√", "×"):
            row["type"] = "judge"
        elif FILL_KEYWORDS.search(content):
            row["type"] = "fill"
        else:
            row["type"] = "essay"

    # Normalize judge answers
    if row.get("type") == "judge" and answer:
        if answer in ("√", "✔", "✓", "对", "正确"):
            row["answer"] = "正确"
        elif answer in ("×", "✗", "✘", "X", "x", "错", "错误"):
            row["answer"] = "错误"
