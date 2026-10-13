"""P1：原文抽取与分块（`AiMcpIntegration.md` §6.2、§6.3；AC-AI-05、AC-AI-06）。"""

from __future__ import annotations

import hashlib
import unittest

from app.services.source_extract import (
    CHUNK_OVERLAP_CHARS,
    CHUNK_TARGET_CHARS,
    chunk_blocks,
    content_hash_of,
    extract_docx,
    extract_pdf,
    normalize_block_text,
    probe_source_structure,
    split_oversized_text,
)
from app.services.upload_limits import UploadValidationError
from tests.ai.fixtures import build_docx, build_pdf


class PdfExtractionTests(unittest.TestCase):
    def test_pages_become_blocks_with_page_locators(self) -> None:
        raw = build_pdf([["Page one body. " * 4], ["Page two body. " * 4], ["Page three. " * 4]])
        result = extract_pdf(raw, max_pages=2000)
        self.assertEqual(result.page_or_block_count, 3)
        self.assertEqual([block.locator["page"] for block in result.blocks], [1, 2, 3])
        self.assertTrue(all(block.locator["kind"] == "pdf_page" for block in result.blocks))

    def test_chunks_do_not_merge_across_pages(self) -> None:
        """§6.2 明确要求不跨 PDF 页合并 chunk。"""

        raw = build_pdf([["Alpha page. " * 6], ["Beta page. " * 6], ["Gamma page. " * 6]])
        chunks = chunk_blocks(extract_pdf(raw, max_pages=2000).blocks, extension="pdf")
        self.assertEqual([chunk.locator["page"] for chunk in chunks], [1, 2, 3])
        for chunk in chunks:
            self.assertEqual(len(chunk.locator["spans"]), 1, chunk.locator)
            self.assertEqual(chunk.locator["kind"], "pdf_page")

    def test_oversized_page_is_split_with_overlap(self) -> None:
        long_line = "Sentence body of an oversized page. " * 200
        result = extract_pdf(build_pdf([[long_line]]), max_pages=2000)
        chunks = chunk_blocks(result.blocks, extension="pdf")
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(chunk.char_count, CHUNK_TARGET_CHARS + CHUNK_OVERLAP_CHARS + 8)
            self.assertEqual(chunk.locator["page"], 1)
        for index in range(len(chunks) - 1):
            tail = chunks[index].content[-CHUNK_OVERLAP_CHARS:]
            self.assertIn(tail, chunks[index + 1].content, "相邻块之间必须有重叠")

    def test_blank_page_is_skipped_with_warning(self) -> None:
        raw = build_pdf([["Real text here. " * 4], [""]])
        result = extract_pdf(raw, max_pages=2000)
        self.assertEqual(len(result.blocks), 1)
        self.assertEqual(result.page_or_block_count, 2)
        self.assertTrue(any("没有可提取文本" in warning for warning in result.warnings), result.warnings)

    def test_pdf_without_any_text_reports_not_found(self) -> None:
        with self.assertRaises(UploadValidationError) as ctx:
            extract_pdf(build_pdf([[""]]), max_pages=2000)
        self.assertEqual(ctx.exception.code, "SOURCE_TEXT_NOT_FOUND")

    def test_page_limit_is_enforced(self) -> None:
        with self.assertRaises(UploadValidationError) as ctx:
            extract_pdf(build_pdf([["a"], ["b"], ["c"]]), max_pages=2)
        self.assertEqual(ctx.exception.code, "SOURCE_PAGE_LIMIT_EXCEEDED")
        self.assertEqual(ctx.exception.context["actual_pages"], 3)

    def test_corrupted_pdf_reports_extract_failed(self) -> None:
        with self.assertRaises(UploadValidationError) as ctx:
            extract_pdf("%PDF-1.4\nnot really a pdf\n".encode("utf-8"), max_pages=2000)
        self.assertEqual(ctx.exception.code, "SOURCE_EXTRACT_FAILED")

    def test_extracted_text_budget_is_enforced(self) -> None:
        raw = build_pdf([["Wide body text. " * 20]])
        with self.assertRaises(UploadValidationError) as ctx:
            extract_pdf(raw, max_pages=2000, max_chars=10)
        self.assertEqual(ctx.exception.code, "SOURCE_TEXT_TOO_LARGE")


class DocxExtractionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = build_docx(
            headings=["第一章 考试说明", "第二章 评分细则"],
            paragraphs=["本资料用于说明考试范围。" * 2, "客观题由系统自动判分。" * 2],
            tables=[[["题型", "分值"], ["单选题", "40"]]],
        )
        self.result = extract_docx(self.raw)

    def test_paragraph_and_table_locators(self) -> None:
        kinds = {block.locator["kind"] for block in self.result.blocks}
        self.assertIn("docx_paragraph", kinds)
        self.assertIn("docx_table_cell", kinds)

        cells = [
            block for block in self.result.blocks if block.locator["kind"] == "docx_table_cell"
        ]
        self.assertEqual(
            {(cell.locator["row"], cell.locator["column"]) for cell in cells},
            {(0, 0), (0, 1), (1, 0), (1, 1)},
        )
        self.assertTrue(all(cell.locator["table"] == 1 for cell in cells))

    def test_headings_are_marked(self) -> None:
        headings = [block for block in self.result.blocks if block.is_heading]
        self.assertEqual(len(headings), 2)
        self.assertEqual(headings[0].locator.get("heading_level"), 1)

    def test_block_count_counts_paragraphs_and_tables(self) -> None:
        # 2 标题 + 2 段落 + 1 表格 = 5 个顶层逻辑块
        self.assertEqual(self.result.page_or_block_count, 5)

    def test_heading_starts_a_new_chunk(self) -> None:
        chunks = chunk_blocks(self.result.blocks, extension="docx")
        self.assertGreaterEqual(len(chunks), 2)
        for chunk in chunks:
            self.assertEqual(
                chunk.content.count("第一章") + chunk.content.count("第二章"),
                1,
                f"一个 chunk 里出现了两个标题：{chunk.content[:40]!r}",
            )
        self.assertIn("第二章", chunks[-1].content)

    def test_chunk_spans_record_every_source_unit(self) -> None:
        chunks = chunk_blocks(self.result.blocks, extension="docx")
        for chunk in chunks:
            self.assertTrue(chunk.locator["spans"])
            self.assertEqual(chunk.locator["kind"], "docx")

    def test_docx_without_text_reports_not_found(self) -> None:
        with self.assertRaises(UploadValidationError) as ctx:
            extract_docx(build_docx())
        self.assertEqual(ctx.exception.code, "SOURCE_TEXT_NOT_FOUND")

    def test_corrupted_docx_reports_extract_failed(self) -> None:
        with self.assertRaises(UploadValidationError) as ctx:
            extract_docx(b"PK\x03\x04broken")
        self.assertEqual(ctx.exception.code, "SOURCE_EXTRACT_FAILED")


class StructureProbeTests(unittest.TestCase):
    """上传期预检：只数页/块，不抽正文。"""

    def test_probe_counts_pdf_pages(self) -> None:
        self.assertEqual(
            probe_source_structure(build_pdf([["a"], ["b"]]), "pdf", max_pages=10), 2
        )

    def test_probe_rejects_page_limit_without_extracting_text(self) -> None:
        with self.assertRaises(UploadValidationError) as ctx:
            probe_source_structure(build_pdf([["a"], ["b"], ["c"]]), "pdf", max_pages=2)
        self.assertEqual(ctx.exception.code, "SOURCE_PAGE_LIMIT_EXCEEDED")

    def test_probe_rejects_corrupted_pdf(self) -> None:
        with self.assertRaises(UploadValidationError) as ctx:
            probe_source_structure(b"%PDF-1.4\ngarbage\n", "pdf", max_pages=10)
        self.assertEqual(ctx.exception.code, "SOURCE_EXTRACT_FAILED")

    def test_probe_counts_docx_logical_blocks(self) -> None:
        raw = build_docx(headings=["H"], paragraphs=["p"], tables=[[["a"]]])
        self.assertEqual(probe_source_structure(raw, "docx", max_pages=10), 3)

    def test_probe_rejects_unknown_extension(self) -> None:
        with self.assertRaises(UploadValidationError) as ctx:
            probe_source_structure(b"%PDF-1.4\n", "txt", max_pages=10)
        self.assertEqual(ctx.exception.code, "SOURCE_TYPE_UNSUPPORTED")


class ChunkingTests(unittest.TestCase):
    def test_short_document_produces_one_chunk(self) -> None:
        raw = build_pdf([["Short page. " * 3]])
        chunks = chunk_blocks(extract_pdf(raw, max_pages=10).blocks, extension="pdf")
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].ordinal, 0)

    def test_ordinals_are_sequential(self) -> None:
        long_line = "Ordinal check body text. " * 300
        chunks = chunk_blocks(
            extract_pdf(build_pdf([[long_line]]), max_pages=10).blocks, extension="pdf"
        )
        self.assertEqual([chunk.ordinal for chunk in chunks], list(range(len(chunks))))

    def test_no_chunk_fully_duplicates_the_previous_one(self) -> None:
        raw = build_docx(paragraphs=[f"第 {index} 段内容。" * 12 for index in range(40)])
        chunks = chunk_blocks(extract_docx(raw).blocks, extension="docx")
        self.assertGreater(len(chunks), 1)
        for index in range(len(chunks) - 1):
            self.assertNotIn(chunks[index].content, chunks[index + 1].content)

    def test_overlap_must_be_smaller_than_target(self) -> None:
        with self.assertRaises(ValueError):
            chunk_blocks([], extension="pdf", target=100, overlap=100)

    def test_char_count_matches_content(self) -> None:
        raw = build_docx(paragraphs=["内容" * 200])
        chunks = chunk_blocks(extract_docx(raw).blocks, extension="docx")
        for chunk in chunks:
            self.assertEqual(chunk.char_count, len(chunk.content))
            self.assertEqual(chunk.content_hash, content_hash_of(chunk.content))

    def test_split_prefers_sentence_boundaries(self) -> None:
        text = ("甲" * 280 + "。") * 3
        pieces = split_oversized_text(text, 300)
        self.assertTrue(all(piece.endswith("。") for piece in pieces), pieces[-1][-5:])
        self.assertTrue(all(len(piece) <= 300 for piece in pieces))

    def test_split_falls_back_to_character_boundaries(self) -> None:
        pieces = split_oversized_text("乙" * 900, 400)
        self.assertEqual([len(piece) for piece in pieces], [400, 400, 100])

    def test_split_returns_single_piece_when_within_limit(self) -> None:
        self.assertEqual(split_oversized_text("短文本", 100), ["短文本"])


class TextNormalizationTests(unittest.TestCase):
    def test_block_text_collapses_spaces_and_drops_blank_lines(self) -> None:
        self.assertEqual(
            normalize_block_text("  行一  \n\n  行二 \t 行三 \n"), "行一\n行二 行三"
        )

    def test_zero_width_characters_are_stripped(self) -> None:
        # ZWSP / ZWNJ / ZWJ / BOM / 软连字符都只是抽取噪声，去掉后不影响词序。
        self.assertEqual(normalize_block_text("甲\u200b乙\ufeff丙"), "甲乙丙")
        self.assertEqual(normalize_block_text("a\u200cb\u200dc"), "abc")
        self.assertEqual(normalize_block_text("软\u00ad连字符"), "软连字符")

    def test_hash_is_literal_any_whitespace_or_width_change_counts(self) -> None:
        """Q122（第二十五轮审计）：内容哈希是落库正文的**逐字**哈希。

        宽度折叠与空白折叠已整体移除 —— 折叠会把"正文不同但折叠后同形"的
        改写当成"内容未变"，导致重抽取留旧正文、引用时效被误判为新鲜。此后
        任何字面量差异（含全/半角、空白）都必须产生不同哈希。
        """

        self.assertNotEqual(content_hash_of("第一段\n\n第二段"), content_hash_of("第一段 第二段"))
        self.assertNotEqual(content_hash_of("ＡＢＣ"), content_hash_of("ABC"))
        self.assertNotEqual(content_hash_of("甲\u3000乙"), content_hash_of("甲 乙"))
        # 逐字性由 sha256 直接背书，防止有人把折叠"顺手"加回来。
        self.assertEqual(
            content_hash_of("ＡＢＣ"), hashlib.sha256("ＡＢＣ".encode("utf-8")).hexdigest()
        )
        self.assertEqual(content_hash_of(""), hashlib.sha256(b"").hexdigest())

    def test_hash_treats_compat_folds_as_content_changes(self) -> None:
        """复核前加固（2026-10-04）：上标/下标、单位连字等兼容分解会改变语义，
        必须按内容变化处理（重跑抽取重建与引用时效都依赖它）。逐字哈希下
        它们是更宽原则的特例，反例保留以防口径回退。"""

        self.assertNotEqual(content_hash_of("2²"), content_hash_of("22"))
        self.assertNotEqual(content_hash_of("H₂O"), content_hash_of("H2O"))
        self.assertNotEqual(content_hash_of("20℃"), content_hash_of("20°C"))

    def test_hash_changes_with_content(self) -> None:
        self.assertNotEqual(content_hash_of("甲"), content_hash_of("乙"))

    def test_hash_is_sha256_hex(self) -> None:
        digest = content_hash_of("内容")
        self.assertEqual(len(digest), 64)
        int(digest, 16)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
