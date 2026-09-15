import io
import unittest
import zipfile

from fastapi import HTTPException

from app.services.upload_limits import (
    UploadValidationError,
    read_limited,
    upload_http_exception,
    validate_row_count,
    validate_zip_archive,
)


class UploadLimitTests(unittest.TestCase):
    def test_read_limited_reads_in_chunks_and_rewinds(self) -> None:
        stream = io.BytesIO(b"abcdef")
        self.assertEqual(read_limited(stream, 6, chunk_size=2), b"abcdef")
        self.assertEqual(stream.tell(), 0)

    def test_read_limited_rejects_oversized_payload(self) -> None:
        with self.assertRaises(UploadValidationError) as raised:
            read_limited(io.BytesIO(b"abcdef"), 5, chunk_size=2)
        self.assertEqual(raised.exception.code, "UPLOAD_TOO_LARGE")
        response = upload_http_exception(raised.exception)
        self.assertIsInstance(response, HTTPException)
        self.assertEqual(response.status_code, 413)

    def test_zip_uncompressed_limit_blocks_compression_bomb(self) -> None:
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("sheet.xml", b"x" * 1024)
        with self.assertRaises(UploadValidationError) as raised:
            validate_zip_archive(
                payload.getvalue(),
                max_uncompressed_bytes=128,
                max_members=10,
                label="XLSX",
            )
        self.assertEqual(raised.exception.code, "UPLOAD_TOO_LARGE")

    def test_zip_member_count_and_row_count_are_bounded(self) -> None:
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr("a", b"1")
            archive.writestr("b", b"2")
        with self.assertRaises(UploadValidationError):
            validate_zip_archive(
                payload.getvalue(),
                max_uncompressed_bytes=1024,
                max_members=1,
                label="DOCX",
            )
        with self.assertRaises(UploadValidationError):
            validate_row_count(11, 10)

