"""P1：原文安全存储（`AiMcpIntegration.md` §6.1；AC-AI-05、AC-AI-07）。

覆盖三件事：

1. **三重校验**（扩展名 / 声明 MIME / 魔数与容器结构）逐条负路径；
2. **内容寻址**：存储键里绝不出现用户输入，路径解析不会逃出存储根；
3. **落盘语义**：幂等、原子、能自愈被损坏的旧文件。
"""

from __future__ import annotations

import unittest
import zipfile
from io import BytesIO
from pathlib import Path

from app.services.source_storage import (
    SourceLimits,
    SourcePayload,
    SourceStorageError,
    prepare_source_payload,
    persist_source_payload,
    read_source_bytes,
    resolve_source_path,
    storage_key_for,
)
from app.services.upload_limits import UploadValidationError
from tests.ai.fixtures import (
    build_docx,
    build_docx_zip_bomb,
    build_pdf,
    build_plain_zip,
)
from tests.ai.storage import temporary_storage_root

LIMITS = SourceLimits(
    max_bytes=1_000_000,
    # python-docx 的默认模板里有 docProps/thumbnail.jpeg 与 fontTable.xml 等成员，
    # **一份内容为空的合法 DOCX 解压后就有约 826 KB**。上限必须明显高于它，
    # 否则"接受一份正常 DOCX"这条用例会因为模板体积而假失败。
    # 生产侧用的是共用的 UPLOAD_MAX_UNCOMPRESSED_BYTES（50 MiB），量级一致。
    max_uncompressed_bytes=2_000_000,
    max_archive_members=100,
    max_pages=10,
)

PDF_BYTES = build_pdf([["Alpha one. " * 4], ["Alpha two. " * 4]])


class _ExpectsValidationError(unittest.TestCase):
    def assertCode(self, expected: str, callable_, *args, **kwargs) -> UploadValidationError:
        with self.assertRaises(UploadValidationError) as ctx:
            callable_(*args, **kwargs)
        self.assertEqual(ctx.exception.code, expected, ctx.exception)
        return ctx.exception


class SourceUploadValidationTests(_ExpectsValidationError):
    def test_rejects_unsupported_extension(self) -> None:
        self.assertCode(
            "SOURCE_TYPE_UNSUPPORTED",
            prepare_source_payload,
            "notes.txt",
            None,
            b"hello",
            limits=LIMITS,
        )

    def test_rejects_filename_without_extension(self) -> None:
        self.assertCode(
            "SOURCE_TYPE_UNSUPPORTED", prepare_source_payload, "lecture", None, PDF_BYTES, limits=LIMITS
        )

    def test_rejects_declared_mime_mismatch(self) -> None:
        self.assertCode(
            "INVALID_UPLOAD",
            prepare_source_payload,
            "paper.pdf",
            "text/plain; charset=utf-8",
            PDF_BYTES,
            limits=LIMITS,
        )

    def test_accepts_absent_declared_mime(self) -> None:
        """客户端不声明 MIME 时以魔数为准，不因为"没声明"就拒绝。"""

        payload = prepare_source_payload("paper.pdf", None, PDF_BYTES, limits=LIMITS)
        self.assertEqual(payload.mime_type, "application/pdf")

    def test_rejects_pdf_without_magic(self) -> None:
        error = self.assertCode(
            "INVALID_UPLOAD",
            prepare_source_payload,
            "paper.pdf",
            None,
            b"this is plain text pretending to be a pdf",
            limits=LIMITS,
        )
        self.assertIn("magic", str(error.context))

    def test_rejects_empty_payload(self) -> None:
        self.assertCode("INVALID_UPLOAD", prepare_source_payload, "paper.pdf", None, b"", limits=LIMITS)

    def test_rejects_docx_that_is_not_a_zip(self) -> None:
        self.assertCode(
            "INVALID_UPLOAD",
            prepare_source_payload,
            "paper.docx",
            None,
            build_pdf([["x"]]),
            limits=LIMITS,
        )

    def test_rejects_zip_that_is_not_wordprocessingml(self) -> None:
        """只检查"是个 ZIP"不够 —— 换个扩展名的 xlsx 也能通过 ZIP 校验。"""

        error = self.assertCode(
            "INVALID_UPLOAD",
            prepare_source_payload,
            "paper.docx",
            None,
            build_plain_zip({"hello.txt": b"not a docx"}),
            limits=LIMITS,
        )
        self.assertIn("missing_members", str(error.context))

    def test_rejects_zip_bomb(self) -> None:
        error = self.assertCode(
            "UPLOAD_TOO_LARGE",
            prepare_source_payload,
            "paper.docx",
            None,
            # 必须高于 LIMITS.max_uncompressed_bytes，否则验的不是"炸弹被拦下"。
            build_docx_zip_bomb(5_000_000),
            limits=LIMITS,
        )
        self.assertEqual(error.context["max_uncompressed_bytes"], LIMITS.max_uncompressed_bytes)

    def test_rejects_oversized_bytes(self) -> None:
        self.assertCode(
            "UPLOAD_TOO_LARGE",
            prepare_source_payload,
            "paper.pdf",
            None,
            PDF_BYTES,
            limits=SourceLimits(16, 50_000, 100, 10),
        )

    def test_accepts_real_docx_and_canonicalises_mime(self) -> None:
        raw = build_docx(headings=["第一章"], paragraphs=["正文段落。"])
        payload = prepare_source_payload("讲义.docx", "application/zip", raw, limits=LIMITS)
        self.assertEqual(
            payload.mime_type,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        self.assertEqual(payload.extension, "docx")

    def test_storage_key_never_contains_user_input(self) -> None:
        payload = prepare_source_payload(
            "../../etc/passwd.pdf", "application/pdf", PDF_BYTES, limits=LIMITS
        )
        self.assertNotIn("passwd", payload.storage_key)
        self.assertNotIn("..", payload.storage_key)
        self.assertEqual(
            payload.storage_key,
            f"sha256/{payload.sha256[:2]}/{payload.sha256}.pdf",
        )

    def test_same_bytes_yield_same_key(self) -> None:
        first = prepare_source_payload("a.pdf", None, PDF_BYTES, limits=LIMITS)
        second = prepare_source_payload("b.pdf", None, PDF_BYTES, limits=LIMITS)
        self.assertEqual(first.storage_key, second.storage_key)


class SourcePathSafetyTests(unittest.TestCase):
    def test_rejects_traversal_key(self) -> None:
        for key in (
            "sha256/aa/../../../../etc/passwd",
            "/etc/passwd",
            "sha256/aa/" + "0" * 64 + ".pdf/../../x",
            "",
        ):
            with self.assertRaises(SourceStorageError) as ctx:
                resolve_source_path(key, root="/tmp/whatever")
            self.assertEqual(ctx.exception.code, "SOURCE_STORAGE_KEY_INVALID", key)

    def test_storage_key_for_rejects_bad_digest(self) -> None:
        for digest in ("", "abc", "Z" * 64, "0" * 63):
            with self.assertRaises(SourceStorageError) as ctx:
                storage_key_for(digest, "pdf")
            self.assertEqual(ctx.exception.code, "SOURCE_STORAGE_KEY_INVALID")

    def test_resolved_path_stays_inside_root(self) -> None:
        digest = "a" * 64
        resolved = resolve_source_path(storage_key_for(digest, "docx"), root="/tmp/root")
        self.assertTrue(resolved.is_relative_to(Path("/tmp/root").resolve()))

    def test_unknown_extension_in_key_is_rejected(self) -> None:
        with self.assertRaises(SourceStorageError):
            resolve_source_path("sha256/aa/" + "a" * 64 + ".exe", root="/tmp/root")


class SourcePersistenceTests(unittest.TestCase):
    def _payload(self) -> SourcePayload:
        return prepare_source_payload("paper.pdf", None, PDF_BYTES, limits=LIMITS)

    def test_persist_is_idempotent_and_atomic(self) -> None:
        payload = self._payload()
        with temporary_storage_root() as root:
            first = persist_source_payload(payload, root=root)
            self.assertEqual(first.read_bytes(), PDF_BYTES)

            before = sorted(p.name for p in root.rglob("*") if p.is_file())
            persist_source_payload(payload, root=root)
            after = sorted(p.name for p in root.rglob("*") if p.is_file())
            self.assertEqual(before, after, "同一份内容重复落盘不应新增文件")
            self.assertFalse(
                [path for path in root.rglob("*.part-*")], "留下了未完成的临时文件"
            )

    def test_persist_repairs_corrupted_existing_file(self) -> None:
        """内容寻址目录被写坏时，下一次落盘应当把它修回正确内容。"""

        payload = self._payload()
        with temporary_storage_root() as root:
            target = persist_source_payload(payload, root=root)
            target.write_bytes(b"corrupted-by-someone-else")
            persist_source_payload(payload, root=root)
            self.assertEqual(target.read_bytes(), PDF_BYTES)

    def test_read_back_matches(self) -> None:
        payload = self._payload()
        with temporary_storage_root() as root:
            persist_source_payload(payload, root=root)
            self.assertEqual(read_source_bytes(payload.storage_key, root=root), PDF_BYTES)

    def test_read_missing_file_reports_structured_error(self) -> None:
        payload = self._payload()
        with temporary_storage_root() as root:
            with self.assertRaises(SourceStorageError) as ctx:
                read_source_bytes(payload.storage_key, root=root)
            self.assertEqual(ctx.exception.code, "SOURCE_STORAGE_MISSING")

    def test_persist_creates_sharded_directories(self) -> None:
        payload = self._payload()
        with temporary_storage_root() as root:
            target = persist_source_payload(payload, root=root)
            self.assertEqual(target.parent.name, payload.sha256[:2])
            self.assertTrue(target.parent.parent.name == "sha256")


class SourceDocxContainerTests(unittest.TestCase):
    def test_docx_missing_content_types_is_rejected(self) -> None:
        """有 word/document.xml 但没有 OPC 清单，同样不是合法 DOCX。"""

        raw = build_plain_zip({"word/document.xml": b"<w:document/>"})
        with self.assertRaises(UploadValidationError) as ctx:
            prepare_source_payload("paper.docx", None, raw, limits=LIMITS)
        self.assertEqual(ctx.exception.code, "INVALID_UPLOAD")
        self.assertIn("[Content_Types].xml", str(ctx.exception.context))

    def test_docx_with_too_many_members_is_rejected(self) -> None:
        raw = build_plain_zip({f"file-{index}.bin": b"x" for index in range(200)})
        with self.assertRaises(UploadValidationError) as ctx:
            prepare_source_payload("paper.docx", None, raw, limits=LIMITS)
        self.assertEqual(ctx.exception.code, "UPLOAD_TOO_LARGE")


class _ZipProbe(unittest.TestCase):
    """确认测试夹具本身是"合法压缩包"，避免上面的用例因为夹具坏掉而假通过。"""

    def test_plain_zip_fixture_is_a_valid_archive(self) -> None:
        with zipfile.ZipFile(BytesIO(build_plain_zip({"a.txt": b"a"}))) as archive:
            self.assertEqual(archive.namelist(), ["a.txt"])


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
