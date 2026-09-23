"""Defensive limits for administrator file uploads.

The multipart parser spools uploads to a temporary file, but application code
must still avoid reading an unbounded payload into memory.  This module keeps
the byte/archive checks in one place so every import endpoint reports the same
machine-readable error contract.
"""

from __future__ import annotations

import io
import zipfile
from typing import BinaryIO

from fastapi import HTTPException, status


class UploadValidationError(ValueError):
    """Raised when an upload is structurally invalid or exceeds a limit."""

    def __init__(self, code: str, message: str, *, context: dict[str, object] | None = None):
        super().__init__(message)
        self.code = code
        self.context = context or {}


#: 需要映射成 413 的"超限"错误码。原文抽取期发现的超限（页数、抽取文本总长）
#: 与上传期的字节超限属于同一类客户端错误，共用同一个 413 口径。
_TOO_LARGE_CODES = frozenset(
    {"UPLOAD_TOO_LARGE", "SOURCE_PAGE_LIMIT_EXCEEDED", "SOURCE_TEXT_TOO_LARGE"}
)


def upload_http_exception(error: UploadValidationError) -> HTTPException:
    status_code = (
        status.HTTP_413_CONTENT_TOO_LARGE
        if error.code in _TOO_LARGE_CODES
        else status.HTTP_422_UNPROCESSABLE_CONTENT
    )
    return HTTPException(
        status_code=status_code,
        detail={"code": error.code, "message": str(error), "context": error.context},
    )


def read_limited(stream: BinaryIO, max_bytes: int, *, chunk_size: int = 1024 * 1024) -> bytes:
    """Read an upload in bounded chunks and reject oversized payloads.

    ``UploadFile.file`` is seekable for the Starlette multipart backend.  A
    seek is deliberately attempted before reading so this helper is safe when
    an endpoint has already inspected the file metadata.
    """

    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    try:
        stream.seek(0)
    except (AttributeError, OSError):
        pass

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = stream.read(min(chunk_size, max_bytes - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise UploadValidationError(
                "UPLOAD_TOO_LARGE",
                "上传文件超过允许大小",
                context={"max_bytes": max_bytes},
            )
        chunks.append(chunk)

    raw = b"".join(chunks)
    try:
        stream.seek(0)
    except (AttributeError, OSError):
        pass
    return raw


def validate_zip_archive(
    raw: bytes,
    *,
    max_uncompressed_bytes: int,
    max_members: int,
    label: str,
) -> None:
    """Validate ZIP metadata before handing XLSX/DOCX to parser libraries."""

    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, OSError) as exc:
        raise UploadValidationError("INVALID_UPLOAD", f"{label} 文件不是有效压缩包") from exc

    with archive:
        infos = archive.infolist()
        if len(infos) > max_members:
            raise UploadValidationError(
                "UPLOAD_TOO_LARGE",
                f"{label} 文件包含过多内部条目",
                context={"max_members": max_members},
            )
        total_uncompressed = 0
        for info in infos:
            # ZIP metadata can overflow platform-sized integers; reject such
            # values before any parser attempts extraction.
            if info.file_size < 0 or info.compress_size < 0:
                raise UploadValidationError("INVALID_UPLOAD", f"{label} 文件压缩元数据无效")
            total_uncompressed += info.file_size
            if total_uncompressed > max_uncompressed_bytes:
                raise UploadValidationError(
                    "UPLOAD_TOO_LARGE",
                    f"{label} 文件解压后超过允许大小",
                    context={"max_uncompressed_bytes": max_uncompressed_bytes},
                )
            if info.file_size > 0 and info.compress_size == 0:
                raise UploadValidationError("INVALID_UPLOAD", f"{label} 文件包含无效压缩条目")


def validate_row_count(count: int, max_rows: int) -> None:
    if count > max_rows:
        raise UploadValidationError(
            "UPLOAD_TOO_LARGE",
            "上传文件包含的题目行数超过限制",
            context={"max_rows": max_rows},
        )
