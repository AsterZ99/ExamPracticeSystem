"""原文安全存储（`AiMcpIntegration.md` §6.1；AC-AI-05、AC-AI-07）。

三条硬规则：

1. **存储键由服务端按内容哈希生成**，路径里不出现任何用户输入 ——
   用户文件名只作为 `original_filename` 入库展示，绝不参与磁盘路径拼接。
2. **三重校验**：扩展名、声明的 MIME、魔数/容器结构必须同时通过。
3. **原子落盘**：先写同目录下的临时文件再 `os.replace`，崩溃不会留下半截原件。

大小上限与压缩包炸弹防护复用现有的 `app/services/upload_limits.py`，
错误契约同为 `{detail:{code,message,context}}`，所以 413/422 的判定口径
与题目导入完全一致。
"""

from __future__ import annotations

import hashlib
import os
import re
import uuid
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException, status

from app.services.upload_limits import (
    UploadValidationError,
    validate_zip_archive,
)

#: 第一阶段只接受文本型 PDF 与 DOCX（§6.1）。
SUPPORTED_EXTENSIONS = ("pdf", "docx")

#: 各扩展名允许的声明 MIME。浏览器/客户端声明得五花八门，
#: 这里只做"声明与扩展名是否自洽"的判断，真正的类型认定靠魔数。
ALLOWED_MIME_TYPES: dict[str, frozenset[str]] = {
    "pdf": frozenset({"application/pdf", "application/x-pdf", "application/octet-stream"}),
    "docx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/zip",
            "application/octet-stream",
        }
    ),
}

#: 落库时使用的规范 MIME，不沿用客户端声明值。
CANONICAL_MIME_TYPES: dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

#: PDF 文件头。
PDF_MAGIC = b"%PDF-"

#: ZIP 容器的三种合法起始签名（普通、空归档、数据描述符）。
ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")

#: DOCX 必须包含的成员：前者是 OPC 容器清单，后者是 WordprocessingML 正文。
#: 只检查"是个 ZIP"是不够的 —— 一个 xlsx 改名成 .docx 同样能通过 ZIP 校验。
DOCX_REQUIRED_MEMBERS = ("[Content_Types].xml", "word/document.xml")

#: 内容寻址键的形状：``sha256/<前两位>/<64位摘要>.<扩展名>``。
#: 校验它是"读路径"的安全前提：即便有人把非法键写进数据库，
#: 也拼不出一个能读任意文件的路径。
STORAGE_KEY_PATTERN = re.compile(
    r"^sha256/[0-9a-f]{2}/[0-9a-f]{64}\.(pdf|docx)$"
)


@dataclass(frozen=True)
class SourceLimits:
    """原文相关的上限。默认取自运行时配置，测试可自由替换。"""

    max_bytes: int
    max_uncompressed_bytes: int
    max_archive_members: int
    max_pages: int

    @classmethod
    def from_settings(cls) -> "SourceLimits":
        from app.core.config import settings

        return cls(
            max_bytes=settings.UPLOAD_MAX_BYTES,
            max_uncompressed_bytes=settings.UPLOAD_MAX_UNCOMPRESSED_BYTES,
            max_archive_members=settings.UPLOAD_MAX_ARCHIVE_MEMBERS,
            max_pages=settings.SOURCE_MAX_PAGES,
        )


@dataclass(frozen=True)
class SourcePayload:
    """一份通过全部校验的原文。`raw` 只在校验/落盘期间存在。"""

    extension: str
    mime_type: str
    sha256: str
    byte_size: int
    storage_key: str
    raw: bytes


class SourceStorageError(Exception):
    """存储层故障（服务端问题，不是客户端上传问题）。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        context: dict[str, object] | None = None,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.context = context or {}
        self.status_code = status_code


def source_storage_http_exception(error: SourceStorageError) -> HTTPException:
    return HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": str(error), "context": error.context},
    )


def extension_of(filename: str | None) -> str:
    """取小写扩展名；没有扩展名返回空串。"""

    if not filename:
        return ""
    _, dot, suffix = filename.rpartition(".")
    return suffix.lower() if dot else ""


def normalize_content_type(declared: str | None) -> str:
    """去掉 MIME 参数（`; charset=...`）并转小写。"""

    return (declared or "").split(";", 1)[0].strip().lower()


def check_extension(filename: str | None) -> str:
    """扩展名必须在受支持列表内，否则 422。"""

    extension = extension_of(filename)
    if extension not in SUPPORTED_EXTENSIONS:
        raise UploadValidationError(
            "SOURCE_TYPE_UNSUPPORTED",
            "只支持文本型 PDF 与 DOCX 资料",
            context={
                "filename": filename or "",
                "supported_extensions": list(SUPPORTED_EXTENSIONS),
            },
        )
    return extension


def check_declared_mime(extension: str, declared: str | None) -> None:
    """声明 MIME 与扩展名必须自洽。客户端不声明（空）时放行，交给魔数判定。"""

    content_type = normalize_content_type(declared)
    if not content_type:
        return
    if content_type not in ALLOWED_MIME_TYPES[extension]:
        raise UploadValidationError(
            "INVALID_UPLOAD",
            "上传文件 MIME 类型与扩展名不匹配",
            context={"extension": extension, "content_type": content_type},
        )


def check_container(extension: str, raw: bytes, limits: SourceLimits) -> None:
    """魔数/容器结构校验，顺带做压缩包炸弹防护。"""

    if not raw:
        raise UploadValidationError("INVALID_UPLOAD", "上传文件为空")

    if extension == "pdf":
        if not raw.startswith(PDF_MAGIC):
            raise UploadValidationError(
                "INVALID_UPLOAD",
                "文件扩展名为 PDF，但内容不是 PDF（缺少 %PDF- 文件头）",
                context={"expected_magic": PDF_MAGIC.decode("ascii", errors="replace")},
            )
        return

    if not raw.startswith(ZIP_MAGICS):
        raise UploadValidationError(
            "INVALID_UPLOAD",
            "文件扩展名为 DOCX，但内容不是 OOXML 压缩包",
        )
    # 先按元数据判炸弹（此时还没让任何解析库碰它），再确认确实是 WordprocessingML。
    validate_zip_archive(
        raw,
        max_uncompressed_bytes=limits.max_uncompressed_bytes,
        max_members=limits.max_archive_members,
        label="DOCX",
    )
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            names = set(archive.namelist())
    except (zipfile.BadZipFile, OSError) as exc:  # pragma: no cover - 上面已验证过
        raise UploadValidationError("INVALID_UPLOAD", "DOCX 文件不是有效压缩包") from exc
    missing = [member for member in DOCX_REQUIRED_MEMBERS if member not in names]
    if missing:
        raise UploadValidationError(
            "INVALID_UPLOAD",
            "压缩包结构不像 DOCX（缺少必需的 OOXML 成员）",
            context={"missing_members": missing},
        )


def storage_key_for(sha256_hex: str, extension: str) -> str:
    """内容寻址键：``sha256/<前两位>/<摘要>.<扩展名>``。

    用摘要前两位分目录，避免单个目录堆几万个文件；同一份内容永远得到同一个键，
    这就是"同哈希文件不重复保存"（AC-AI-07）的实现基础。
    """

    if not re.fullmatch(r"[0-9a-f]{64}", sha256_hex):
        raise SourceStorageError(
            "SOURCE_STORAGE_KEY_INVALID",
            "内部错误：SHA-256 摘要格式非法",
        )
    return f"sha256/{sha256_hex[:2]}/{sha256_hex}.{extension}"


def resolve_source_path(storage_key: str, *, root: str | Path) -> Path:
    """把存储键解析为绝对路径，并确认它没有逃出存储根。"""

    if not STORAGE_KEY_PATTERN.match(storage_key or ""):
        raise SourceStorageError(
            "SOURCE_STORAGE_KEY_INVALID",
            "内部错误：存储键格式非法",
            context={"storage_key": storage_key},
        )
    root_path = Path(root).expanduser().resolve()
    candidate = (root_path / storage_key).resolve()
    if root_path not in candidate.parents:
        raise SourceStorageError(
            "SOURCE_STORAGE_KEY_INVALID",
            "内部错误：存储键解析后落在存储根之外",
            context={"storage_key": storage_key},
        )
    return candidate


def prepare_source_payload(
    filename: str | None,
    declared_content_type: str | None,
    raw: bytes,
    *,
    limits: SourceLimits | None = None,
) -> SourcePayload:
    """执行全部上传期校验并算出内容寻址键。**纯函数**，不碰文件系统。"""

    effective = limits if limits is not None else SourceLimits.from_settings()
    extension = check_extension(filename)
    check_declared_mime(extension, declared_content_type)
    check_container(extension, raw, effective)
    if len(raw) > effective.max_bytes:
        raise UploadValidationError(
            "UPLOAD_TOO_LARGE",
            "上传文件超过允许大小",
            context={"max_bytes": effective.max_bytes},
        )

    digest = hashlib.sha256(raw).hexdigest()
    return SourcePayload(
        extension=extension,
        mime_type=CANONICAL_MIME_TYPES[extension],
        sha256=digest,
        byte_size=len(raw),
        storage_key=storage_key_for(digest, extension),
        raw=raw,
    )


def _existing_file_matches(path: Path, expected_sha256: str, expected_size: int) -> bool:
    """确认已存在的原件就是同一份内容（内容寻址的自愈检查）。"""

    try:
        if path.stat().st_size != expected_size:
            return False
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest() == expected_sha256
    except OSError:
        return False


def persist_source_payload(payload: SourcePayload, *, root: str | Path) -> Path:
    """把原件原子写入存储根，返回落盘路径。

    幂等：内容已存在且校验一致时直接返回，不重写（AC-AI-07）。
    """

    target = resolve_source_path(payload.storage_key, root=root)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SourceStorageError(
            "SOURCE_STORAGE_UNAVAILABLE",
            "无法创建原文存储目录",
            context={"storage_root": str(root)},
        ) from exc

    if target.exists() and _existing_file_matches(
        target, payload.sha256, payload.byte_size
    ):
        return target

    staging = target.with_name(f".{target.name}.part-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    try:
        with staging.open("wb") as handle:
            handle.write(payload.raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staging, target)
    except OSError as exc:
        staging.unlink(missing_ok=True)
        raise SourceStorageError(
            "SOURCE_STORAGE_UNAVAILABLE",
            "写入原文存储失败",
            context={"storage_key": payload.storage_key},
        ) from exc
    return target


def read_source_bytes(storage_key: str, *, root: str | Path) -> bytes:
    """按存储键读回原件；键非法或文件缺失都抛结构化错误。"""

    path = resolve_source_path(storage_key, root=root)
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise SourceStorageError(
            "SOURCE_STORAGE_MISSING",
            "原文文件在存储中不存在",
            context={"storage_key": storage_key},
        ) from exc
    except OSError as exc:  # pragma: no cover - 依赖具体文件系统
        raise SourceStorageError(
            "SOURCE_STORAGE_UNAVAILABLE",
            "读取原文存储失败",
            context={"storage_key": storage_key},
        ) from exc
