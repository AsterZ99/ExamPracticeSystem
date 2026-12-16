"""P1 测试的共享构造器。

三件事：造出**结构合法**的最小 PDF/DOCX、造出 Starlette 的 `UploadFile`、
以及一个"全部模型都在 metadata 里"的内存库会话。

手写 PDF 而不是引入 reportlab：`pypdf` 只要求容器结构合法，
手写能把 xref 偏移算准，也让测试对第三方库的版本变化不敏感。
注意手工 PDF 用 WinAnsiEncoding，**只能放 ASCII**，中文用例走 DOCX。
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import app.models  # noqa: F401  # 触发 models 包的导入，把全部表注册进 Base.metadata
from app.core.database import Base
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from starlette.datastructures import Headers, UploadFile

# 让 SQLite 能对 `bigint PK` 自增（PostgreSQL 侧渲染不变）。必须在使用
# sqlite_session() 之前导入，`@compiles` 是导入即生效的注册。
from tests.ai import sqlite_compat  # noqa: F401  # isort: skip


#: 第二十六轮审计 Q123 回归用的**真实旧算法**（HEAD `d337ad7` 被 Q122 替换
#: 前的 `source_extract.normalize_for_hash`）：宽度折叠（仅全角 ASCII 变体
#: U+FF01–FF5E）+ 空白折叠。旧候选快照的裸摘要可能由它产生 —— 当刷新后的
#: 新正文恰好等于旧正文的规范化结果时，它与新逐字哈希**同值**，字符串相等
#: 不能证明正文未变，必须由算法身份区分。
_LEGACY_WIDTH_FOLD = {cp: chr(cp - 0xFEE0) for cp in range(0xFF01, 0xFF5F)}
_LEGACY_WHITESPACE_RUN = re.compile(r"\s+")


def legacy_folded_hash(text: str) -> str:
    """旧口径（宽度+空白折叠）SHA-256 —— 仅供构造历史候选快照的回归。"""

    folded = (text or "").translate(_LEGACY_WIDTH_FOLD)
    normalized = _LEGACY_WHITESPACE_RUN.sub(" ", folded).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def build_pdf(pages_of_lines: list[list[str]]) -> bytes:
    """按页构造一个结构合法的最小 PDF（每页若干行文本）。"""

    objects: list[tuple[int, bytes]] = []
    page_numbers = [4 + 2 * index for index in range(len(pages_of_lines))]
    content_numbers = [5 + 2 * index for index in range(len(pages_of_lines))]

    objects.append((1, b"<< /Type /Catalog /Pages 2 0 R >>"))
    kids = " ".join(f"{number} 0 R" for number in page_numbers)
    objects.append(
        (2, f"<< /Type /Pages /Kids [{kids}] /Count {len(pages_of_lines)} >>".encode())
    )
    objects.append(
        (
            3,
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
            b"/Encoding /WinAnsiEncoding >>",
        )
    )

    for index, lines in enumerate(pages_of_lines):
        objects.append(
            (
                page_numbers[index],
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> "
                    f"/Contents {content_numbers[index]} 0 R >>"
                ).encode(),
            )
        )
        body = ["BT /F1 12 Tf 72 720 Td"]
        for position, line in enumerate(lines):
            escaped = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
            if position:
                body.append("0 -14 Td")
            body.append(f"({escaped}) Tj")
        body.append("ET")
        stream = " ".join(body).encode("latin-1")
        objects.append(
            (
                content_numbers[index],
                b"<< /Length "
                + str(len(stream)).encode()
                + b" >>\nstream\n"
                + stream
                + b"\nendstream",
            )
        )

    objects.sort()
    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for number, data in objects:
        offsets[number] = len(out)
        out += f"{number} 0 obj\n".encode() + data + b"\nendobj\n"

    xref_position = len(out)
    highest = max(offsets)
    out += f"xref\n0 {highest + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for number in range(1, highest + 1):
        out += f"{offsets[number]:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {highest + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_position}\n%%EOF\n"
    ).encode()
    return bytes(out)


def build_docx(
    *,
    headings: list[str] | None = None,
    paragraphs: list[str] | None = None,
    tables: list[list[list[str]]] | None = None,
) -> bytes:
    """构造一个含标题、段落与表格的 DOCX。"""

    from docx import Document

    document = Document()
    for heading in headings or []:
        document.add_heading(heading, level=1)
    for paragraph in paragraphs or []:
        document.add_paragraph(paragraph)
    for table_rows in tables or []:
        if not table_rows:
            continue
        table = document.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for row_index, row in enumerate(table_rows):
            for column_index, value in enumerate(row):
                table.cell(row_index, column_index).text = value
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def build_plain_zip(members: dict[str, bytes]) -> bytes:
    """构造一个与 DOCX 无关的普通 ZIP（用来验证"ZIP ≠ DOCX"）。"""

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)
    return buffer.getvalue()


def build_docx_zip_bomb(uncompressed_bytes: int) -> bytes:
    """构造一个压缩比极高、解压后超限的 DOCX 容器（ZIP 炸弹）。"""

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", b"\x00" * uncompressed_bytes)
    return buffer.getvalue()


def make_upload(
    filename: str | None,
    data: bytes,
    content_type: str | None = "application/pdf",
) -> UploadFile:
    """造一个 Starlette UploadFile；`content_type=None` 表示客户端没声明 MIME。"""

    headers = Headers({"content-type": content_type}) if content_type else Headers({})
    return UploadFile(file=io.BytesIO(data), filename=filename, headers=headers, size=len(data))


@contextmanager
def sqlite_session() -> Iterator[Session]:
    """内存库会话：全部表按模型定义建好，用于不依赖 PostgreSQL 的用例。"""

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


class FakeAdmin:
    """只提供 API 处理器真正会读的那一个字段。"""

    def __init__(self, user_id: int = 1) -> None:
        self.id = user_id


def error_payload(exc: Any) -> dict[str, Any]:
    """把 HTTPException 的 detail 规整成可断言的字典。"""

    detail = getattr(exc, "detail", None)
    if isinstance(detail, dict):
        return detail
    return {"message": detail}
