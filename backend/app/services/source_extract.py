"""原文抽取与分块（`AiMcpIntegration.md` §6.2、§6.3；AC-AI-05、AC-AI-06）。

抽取阶段只做一件事：把原件变成一串**带 locator 的文本块**，让任何一段文本都能
指回原件位置。

- PDF 按页抽取并保留页码，**不跨页合并**；
- DOCX 按标题、段落和表格抽取，表格保留表格号与行列位置；
- 空白页/无法提取文字的页记 warning；整份无有效文本时抛
  ``SOURCE_TEXT_NOT_FOUND``；
- 首期不调用 OCR，也不把乱码或空文本当成成功。

分块阶段按 §6.3：自然段优先、目标约 1000 字、相邻重叠约 150 字，
超长段落先按句子边界拆、仍超长才按字符边界拆。
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator

from app.services.upload_limits import UploadValidationError

#: 分块目标长度（字符）。
CHUNK_TARGET_CHARS = 1000

#: 相邻块的重叠长度（字符）。
CHUNK_OVERLAP_CHARS = 150

#: 抽取出的正文总长上限（§6.1「抽取文本不得超过 50 MiB」由调用方按配置传入，
#: 这里只作为硬兜底，避免调用方忘记传参时无限膨胀）。
DEFAULT_MAX_EXTRACTED_CHARS = 50 * 1024 * 1024

#: warning 列表最多保留多少条，避免一份 2000 页的扫描件把日志撑爆。
MAX_WARNINGS = 20

_SENTENCE_BOUNDARY = re.compile(r"(?<=[。！？；!?;…])")
_INLINE_SPACE_RUN = re.compile(r"[ \t\u3000\u00a0]+")
_WHITESPACE_RUN = re.compile(r"\s+")

#: PDF 文本里的软连字符/零宽字符，属于抽取噪声，统一清掉。
_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\ufeff\u00ad]")


@dataclass(frozen=True)
class ExtractedBlock:
    """一个可回溯的原始文本单元。"""

    index: int
    text: str
    locator: dict[str, Any]
    is_heading: bool = False


@dataclass(frozen=True)
class ExtractionResult:
    blocks: list[ExtractedBlock]
    #: PDF 为页数，DOCX 为顶层逻辑块数（段落 + 表格）。
    page_or_block_count: int
    char_count: int
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SourceChunk:
    ordinal: int
    content: str
    content_hash: str
    locator: dict[str, Any]
    char_count: int


def normalize_block_text(text: str) -> str:
    """落库用的轻量规范化：逐行去首尾空白、折叠行内空白、丢弃空行。

    只做"不影响阅读"的清理，不改动字词顺序，也**不做**大小写或全半角转换。
    """

    if not text:
        return ""
    cleaned = _ZERO_WIDTH.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [_INLINE_SPACE_RUN.sub(" ", line).strip() for line in cleaned.split("\n")]
    return "\n".join(line for line in lines if line)


#: 内容哈希的宽度折叠白名单 —— **仅**全角 ASCII 变体（U+FF01–U+FF5E）
#: 折叠为对应 ASCII，与 `ai_audit._WIDTH_FOLD` 同一条安全清单。不做广义
#: NFKC：上标/下标（`²`/`₂`）、罗马数字（`Ⅲ`）、单位连字（`℃`）等兼容
#: 分解会把有语义的字符折成普通数字/字母（`2²` → `22`），属于内容变化
#: 而不是排版（第二十轮审计 Q117 的同类问题，2026-10-04 收窄）。
_WIDTH_FOLD = {cp: chr(cp - 0xFEE0) for cp in range(0xFF01, 0xFF5F)}


def normalize_for_hash(text: str) -> str:
    """计算内容哈希前的规范化：宽度折叠（仅全角 ASCII 变体，U+FF01–FF5E
    折叠为对应 ASCII）+ 所有空白折叠成单个空格。

    这样"同一段文字因为换行/缩进/全角变体不同"不会被当成内容变化，
    文档更新时才能只重建真正变化的 chunk（§6.3）。
    不做广义 NFKC：上标/下标、单位连字等兼容分解会把有语义的字符折成
    普通数字/字母（`2²` 会变成 `22`），必须按内容变化处理。
    """

    folded = (text or "").translate(_WIDTH_FOLD)
    return _WHITESPACE_RUN.sub(" ", folded).strip()


def content_hash_of(text: str) -> str:
    return hashlib.sha256(normalize_for_hash(text).encode("utf-8")).hexdigest()


def _check_char_budget(chars: int, limit: int) -> None:
    if chars > limit:
        raise UploadValidationError(
            "SOURCE_TEXT_TOO_LARGE",
            "抽取出的文本超过允许大小",
            context={"max_chars": limit, "actual_chars": chars},
        )


def extract_pdf(raw: bytes, *, max_pages: int, max_chars: int = DEFAULT_MAX_EXTRACTED_CHARS) -> ExtractionResult:
    """按页抽取 PDF 文本，页码保留在 locator 里。"""

    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(raw), strict=False)
        page_total = len(reader.pages)
    except (PdfReadError, ValueError, OSError, KeyError, AttributeError) as exc:
        raise UploadValidationError(
            "SOURCE_EXTRACT_FAILED", "PDF 文件无法解析，可能已损坏"
        ) from exc

    if page_total == 0:
        raise UploadValidationError("SOURCE_TEXT_NOT_FOUND", "PDF 没有任何页面")
    if page_total > max_pages:
        raise UploadValidationError(
            "SOURCE_PAGE_LIMIT_EXCEEDED",
            "PDF 页数超过限制",
            context={"max_pages": max_pages, "actual_pages": page_total},
        )

    blocks: list[ExtractedBlock] = []
    warnings: list[str] = []
    blank_pages: list[int] = []
    total_chars = 0

    for page_index, page in enumerate(reader.pages, start=1):
        try:
            raw_text = page.extract_text() or ""
        except (PdfReadError, ValueError, OSError, KeyError, AttributeError) as exc:
            # 单页失败不该丢掉整份资料：记 warning 后跳过该页。
            if len(warnings) < MAX_WARNINGS:
                warnings.append(f"第 {page_index} 页文本提取失败：{type(exc).__name__}")
            blank_pages.append(page_index)
            continue
        text = normalize_block_text(raw_text)
        if not text:
            blank_pages.append(page_index)
            if len(warnings) < MAX_WARNINGS:
                warnings.append(f"第 {page_index} 页没有可提取文本（可能是扫描页）")
            continue
        total_chars += len(text)
        _check_char_budget(total_chars, max_chars)
        blocks.append(
            ExtractedBlock(
                index=len(blocks),
                text=text,
                locator={"kind": "pdf_page", "page": page_index},
            )
        )

    if not blocks:
        raise UploadValidationError(
            "SOURCE_TEXT_NOT_FOUND",
            "整份 PDF 没有可提取的文本（首期不支持扫描件/OCR）",
            context={"pages": page_total},
        )

    if blank_pages and len(warnings) < MAX_WARNINGS:
        warnings.append(
            f"共 {len(blank_pages)} 页没有文本（第 {blank_pages[:5]}…）" if len(blank_pages) > 5 else
            f"共 {len(blank_pages)} 页没有文本（第 {blank_pages}）"
        )

    return ExtractionResult(
        blocks=blocks,
        page_or_block_count=page_total,
        char_count=total_chars,
        warnings=warnings,
    )


def _iter_docx_content(document: Any) -> Iterator[tuple[str, Any]]:
    """按文档顺序产出 ("paragraph"|"table", item)。

    python-docx 1.1 提供 `iter_inner_content()`；老版本回退到手工遍历 body，
    这样单元测试不必绑定具体小版本。
    """

    iterator = getattr(document, "iter_inner_content", None)
    if callable(iterator):
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        for item in iterator():
            if isinstance(item, Paragraph):
                yield "paragraph", item
            elif isinstance(item, Table):
                yield "table", item
        return

    from docx.oxml.ns import qn  # pragma: no cover - 兼容分支
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield "paragraph", Paragraph(child, document)
        elif child.tag == qn("w:tbl"):
            yield "table", Table(child, document)


def _heading_level(paragraph: Any) -> int | None:
    style = getattr(paragraph, "style", None)
    name = (getattr(style, "name", "") or "").strip()
    if not name.lower().startswith("heading"):
        return None
    digits = "".join(ch for ch in name if ch.isdigit())
    return int(digits) if digits else 1


def extract_docx(raw: bytes, *, max_chars: int = DEFAULT_MAX_EXTRACTED_CHARS) -> ExtractionResult:
    """按标题、段落、表格抽取 DOCX，表格保留表格号与行列位置。"""

    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError

    try:
        document = Document(io.BytesIO(raw))
    except (
        PackageNotFoundError,
        # python-docx 会把损坏的容器问题以 zipfile.BadZipFile 抛出来，
        # 它直接继承 Exception（**不是** OSError），只捕 OSError 会漏掉最常见的
        # "文件被截断/内容被替换" 场景，让 500 冒到接口层。
        zipfile.BadZipFile,
        ValueError,
        KeyError,
        OSError,
        AttributeError,
    ) as exc:
        raise UploadValidationError(
            "SOURCE_EXTRACT_FAILED", "DOCX 文件无法解析，可能已损坏"
        ) from exc

    blocks: list[ExtractedBlock] = []
    warnings: list[str] = []
    logical_blocks = 0
    table_index = 0
    total_chars = 0

    for kind, item in _iter_docx_content(document):
        logical_blocks += 1
        if kind == "paragraph":
            text = normalize_block_text(item.text)
            if not text:
                continue
            total_chars += len(text)
            _check_char_budget(total_chars, max_chars)
            level = _heading_level(item)
            locator: dict[str, Any] = {"kind": "docx_paragraph", "block": len(blocks)}
            if level is not None:
                locator["heading_level"] = level
            blocks.append(
                ExtractedBlock(
                    index=len(blocks), text=text, locator=locator, is_heading=level is not None
                )
            )
            continue

        table_index += 1
        # ⚠️ 这里必须**持有元素本身**而不是 `id(cell._tc)`：lxml 的元素代理是临时对象，
        # 被回收后地址会被复用，用 `id()` 去重会把合法单元格误判成重复（实测漏掉一格）。
        # 集合里存元素引用同时也把代理钉住了，地址不会再复用。
        seen_cells: set[Any] = set()
        for row_index, row in enumerate(item.rows):
            for column_index, cell in enumerate(row.cells):
                marker = cell._tc
                if marker in seen_cells:
                    # 合并单元格在 python-docx 里会被重复列出，只记首次出现的位置。
                    continue
                seen_cells.add(marker)
                text = normalize_block_text(cell.text)
                if not text:
                    continue
                total_chars += len(text)
                _check_char_budget(total_chars, max_chars)
                blocks.append(
                    ExtractedBlock(
                        index=len(blocks),
                        text=text,
                        locator={
                            "kind": "docx_table_cell",
                            "table": table_index,
                            "row": row_index,
                            "column": column_index,
                        },
                    )
                )

    if not blocks:
        raise UploadValidationError(
            "SOURCE_TEXT_NOT_FOUND", "整份 DOCX 没有可提取的文本"
        )
    if table_index and len(warnings) < MAX_WARNINGS:
        warnings.append(f"已抽取 {table_index} 张表格")

    return ExtractionResult(
        blocks=blocks,
        page_or_block_count=logical_blocks,
        char_count=total_chars,
        warnings=warnings,
    )


def extract_source(
    raw: bytes,
    extension: str,
    *,
    max_pages: int,
    max_chars: int = DEFAULT_MAX_EXTRACTED_CHARS,
) -> ExtractionResult:
    """按扩展名分发到具体抽取器。"""

    if extension == "pdf":
        return extract_pdf(raw, max_pages=max_pages, max_chars=max_chars)
    if extension == "docx":
        return extract_docx(raw, max_chars=max_chars)
    raise UploadValidationError(
        "SOURCE_TYPE_UNSUPPORTED",
        "只支持文本型 PDF 与 DOCX 资料",
        context={"extension": extension},
    )


def probe_source_structure(raw: bytes, extension: str, *, max_pages: int) -> int:
    """**廉价**结构探针：只打开容器并数页/块，不抽取正文。

    上传期用它就能给出结构化 413/422（损坏文件、页数超限），而不必把
    整份文档的文本解析拖进 HTTP 请求里 —— 正文抽取是耗时的部分，
    必须留在带真实进度的任务里做。「无文本资料」由抽取任务或
    `POST /source-document-versions/{id}/process` 的完整预检负责判定。
    """

    if extension == "pdf":
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            page_total = len(PdfReader(io.BytesIO(raw), strict=False).pages)
        except (PdfReadError, ValueError, OSError, KeyError, AttributeError) as exc:
            raise UploadValidationError(
                "SOURCE_EXTRACT_FAILED", "PDF 文件无法解析，可能已损坏"
            ) from exc
        if page_total == 0:
            raise UploadValidationError("SOURCE_TEXT_NOT_FOUND", "PDF 没有任何页面")
        if page_total > max_pages:
            raise UploadValidationError(
                "SOURCE_PAGE_LIMIT_EXCEEDED",
                "PDF 页数超过限制",
                context={"max_pages": max_pages, "actual_pages": page_total},
            )
        return page_total

    if extension == "docx":
        from docx import Document
        from docx.opc.exceptions import PackageNotFoundError

        try:
            document = Document(io.BytesIO(raw))
            return sum(1 for _ in _iter_docx_content(document))
        except (PackageNotFoundError, ValueError, KeyError, OSError, AttributeError) as exc:
            raise UploadValidationError(
                "SOURCE_EXTRACT_FAILED", "DOCX 文件无法解析，可能已损坏"
            ) from exc

    raise UploadValidationError(
        "SOURCE_TYPE_UNSUPPORTED",
        "只支持文本型 PDF 与 DOCX 资料",
        context={"extension": extension},
    )


def split_oversized_text(text: str, limit: int) -> list[str]:
    """把超长段落先按句子边界、仍超长再按字符边界拆成不超过 limit 的片段。"""

    if len(text) <= limit:
        return [text]

    pieces: list[str] = []
    for sentence in _SENTENCE_BOUNDARY.split(text):
        if not sentence:
            continue
        if len(sentence) <= limit:
            pieces.append(sentence)
            continue
        for offset in range(0, len(sentence), limit):
            pieces.append(sentence[offset : offset + limit])

    merged: list[str] = []
    for piece in pieces:
        if merged and len(merged[-1]) + len(piece) <= limit:
            merged[-1] = merged[-1] + piece
        else:
            merged.append(piece)
    return merged


def _segments(blocks: Iterable[ExtractedBlock], target: int) -> list[tuple[str, dict[str, Any], bool]]:
    """把块展开成 (片段文本, locator, 是否标题) 序列，超长块已按边界拆开。"""

    segments: list[tuple[str, dict[str, Any], bool]] = []
    for block in blocks:
        pieces = split_oversized_text(block.text, target)
        for position, piece in enumerate(pieces):
            segments.append((piece, block.locator, block.is_heading and position == 0))
    return segments


def _dedupe_spans(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    for span in spans:
        if not deduped or deduped[-1] != span:
            deduped.append(span)
    return deduped


def _chunk_locator(extension: str, spans: list[dict[str, Any]]) -> dict[str, Any]:
    """chunk 的定位信息：既给出主定位，也给出它覆盖到的全部原始单元。"""

    if extension == "pdf":
        return {
            "kind": "pdf_page",
            "page": spans[0].get("page"),
            "spans": spans,
        }
    return {"kind": "docx", "spans": spans}


def chunk_blocks(
    blocks: list[ExtractedBlock],
    *,
    extension: str,
    target: int = CHUNK_TARGET_CHARS,
    overlap: int = CHUNK_OVERLAP_CHARS,
) -> list[SourceChunk]:
    """按 §6.3 分块。

    PDF 的每个块就是一页，天然满足"不跨页合并"；DOCX 允许跨段落合并，
    但标题会强制开启新块。
    """

    if target <= 0:
        raise ValueError("target 必须为正数")
    if overlap < 0 or overlap >= target:
        raise ValueError("overlap 必须满足 0 <= overlap < target")

    chunks: list[SourceChunk] = []
    current: list[tuple[str, dict[str, Any]]] = []
    #: `current` 的总长，以及其中属于"重叠"的部分。判定是否该切块时只看新增部分，
    #: 这样每个 chunk 的长度落在 `target` 到 `target + overlap` 之间。
    current_length = 0
    carry_length = 0
    has_new = False

    def emit() -> None:
        nonlocal current, current_length, carry_length, has_new
        if not has_new or not current:
            return
        content = "\n".join(text for text, _ in current)
        spans = _dedupe_spans([locator for _, locator in current])
        chunks.append(
            SourceChunk(
                ordinal=len(chunks),
                content=content,
                content_hash=content_hash_of(content),
                locator=_chunk_locator(extension, spans),
                char_count=len(content),
            )
        )
        # 重叠优先保留**完整的片段**，避免从句子中间切断；
        # 但末段本身超过 overlap 时必须退化成按字符边界重叠，
        # 否则超长段落会退化成"相邻块零重叠"，违反 §6.3。
        carry: list[tuple[str, dict[str, Any]]] = []
        carried = 0
        for position in range(len(current) - 1, -1, -1):
            text, locator = current[position]
            if carried + len(text) > overlap:
                break
            if position == 0:
                # 整块都被当成重叠 = 下一块原样复制这一块，没有意义。
                # 至少留一个片段不重叠，重叠才是"衔接"而不是"复制"。
                break
            carry.insert(0, (text, locator))
            carried += len(text)
        if not carry and overlap > 0 and len(content) > overlap:
            carry = [(content[-overlap:], current[-1][1])]
            carried = overlap
        current = carry
        current_length = carried
        carry_length = carried
        has_new = False

    # PDF：每页独立成一个合并单元（§6.2「不跨 PDF 页合并 chunk」）。
    units: list[list[ExtractedBlock]]
    if extension == "pdf":
        units = [[block] for block in blocks]
    else:
        units = [blocks]

    for unit in units:
        # 每个合并单元是独立的分块上下文：PDF 的重叠**不得跨页**传递，
        # 否则上一页的尾句会出现在下一页的 chunk 里（违反 §6.2）。
        current = []
        current_length = 0
        carry_length = 0
        has_new = False
        for text, locator, is_heading in _segments(unit, target):
            if is_heading and has_new:
                emit()
            if has_new and current_length - carry_length + len(text) > target:
                emit()
            current.append((text, locator))
            current_length += len(text)
            has_new = True
        emit()

    return chunks
