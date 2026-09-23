"""P3：MCP 只读工具 service（§10.2 P3 子集、§8 契约；AC-AI-16、AC-AI-18）。

SQLite 内存库。语义检索在这里天然走降级/不可用分支 —— 真库检索已由
P2 的 `test_ai_search_live.py` 验过，本文件只钉工具层的**边界与形状**：
重名不自动选、越界不给探测信号、无资料返回结构化 unavailable 而非空结果。
"""

from __future__ import annotations

import unittest

from app.models.bank_source_version import BankSourceVersion
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.services import ai_mcp_tools, ai_search
from app.services.ai_mcp_tools import ToolInputError
from sqlalchemy.orm import Session

from .fixtures import sqlite_session

BANK_A = 1
BANK_B = 2


def seed(db: Session, *, status_a: str = "ready") -> None:
    """A 库绑版本 11（默认 ready），B 库绑版本 22。BANK_A/BANK_B 题库行也建上。"""

    db.add(QuestionBank(id=BANK_A, name="高一物理", sort_order=0, is_default=False))
    db.add(QuestionBank(id=BANK_B, name="高二化学", sort_order=1, is_default=False))
    db.add(SourceDocument(id=1, title="物理资料"))
    db.add(
        SourceDocumentVersion(
            id=11, document_id=1, version_number=1, original_filename="a.pdf",
            storage_key="k11", sha256="h11", mime_type="application/pdf",
            byte_size=1, status=status_a,
        )
    )
    db.add(SourceDocument(id=2, title="化学资料"))
    db.add(
        SourceDocumentVersion(
            id=22, document_id=2, version_number=1, original_filename="b.pdf",
            storage_key="k22", sha256="h22", mime_type="application/pdf",
            byte_size=1, status="ready",
        )
    )
    db.add(BankSourceVersion(bank_id=BANK_A, source_version_id=11, is_active=True, priority=0))
    db.add(BankSourceVersion(bank_id=BANK_B, source_version_id=22, is_active=True, priority=0))
    for chunk_id, ordinal, content in (
        (101, 0, "牛顿第二定律 F=ma 只适用于惯性参考系。"),
        (102, 1, "电场强度与电势的关系。"),
    ):
        db.add(
            SourceChunk(
                id=chunk_id, source_version_id=11, ordinal=ordinal,
                content=content, content_hash=f"c{chunk_id}",
                locator={"page": ordinal + 1}, char_count=len(content),
            )
        )
    db.commit()


class ResolveBankTests(unittest.TestCase):
    def test_by_numeric_id(self) -> None:
        with sqlite_session() as db:
            seed(db)
            out = ai_mcp_tools.resolve_bank(db, "1")
            self.assertEqual(out["status"], "unique")
            self.assertEqual(out["banks"][0]["name"], "高一物理")

    def test_by_exact_name(self) -> None:
        with sqlite_session() as db:
            seed(db)
            out = ai_mcp_tools.resolve_bank(db, "高二化学")
            self.assertEqual(out["status"], "unique")
            self.assertEqual(out["banks"][0]["bank_id"], BANK_B)

    def test_duplicate_names_are_ambiguous_never_auto_selected(self) -> None:
        """AC-AI-16：重名返回 ambiguous，Agent 必须让用户选。"""

        with sqlite_session() as db:
            seed(db)
            db.add(QuestionBank(id=3, name="高一物理", sort_order=2, is_default=False))
            db.commit()
            out = ai_mcp_tools.resolve_bank(db, "高一物理")
            self.assertEqual(out["status"], "ambiguous")
            self.assertEqual(len(out["banks"]), 2)
            self.assertEqual({b["bank_id"] for b in out["banks"]}, {BANK_A, 3})

    def test_not_found(self) -> None:
        with sqlite_session() as db:
            seed(db)
            for probe in ("999", "不存在的库"):
                with self.subTest(probe=probe):
                    out = ai_mcp_tools.resolve_bank(db, probe)
                    self.assertEqual(out["status"], "not_found")
                    self.assertEqual(out["banks"], [])

    def test_empty_input(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(ToolInputError):
                ai_mcp_tools.resolve_bank(db, "   ")


class BankContextTests(unittest.TestCase):
    def _context(self, db: Session, **kwargs: object) -> dict:
        return ai_mcp_tools.get_bank_ai_context(db, BANK_A, **kwargs)

    def test_none_state(self) -> None:
        with sqlite_session() as db:
            db.add(QuestionBank(id=BANK_A, name="空库", sort_order=0, is_default=False))
            db.commit()
            out = self._context(db)
            self.assertEqual(out["source_status"], "none")
            self.assertFalse(out["capabilities"]["generate_explanation"])
            self.assertTrue(out["capabilities"]["rule_audit"])
            self.assertIn("不能生成原文解析", out["message"])

    def test_ready_state_full_capabilities(self) -> None:
        with sqlite_session() as db:
            seed(db)
            out = self._context(db)
            self.assertEqual(out["source_status"], "ready")
            caps = out["capabilities"]
            self.assertTrue(
                caps["factual_audit"] and caps["generate_explanation"]
                and caps["revise_explanation"] and caps["rule_audit"]
            )
            self.assertEqual(out["ready_source_count"], 1)
            self.assertEqual(out["bank_name"], "高一物理")

    def test_processing_state(self) -> None:
        with sqlite_session() as db:
            seed(db, status_a="extracting")
            out = self._context(db)
            self.assertEqual(out["source_status"], "processing")
            self.assertFalse(out["capabilities"]["generate_explanation"])

    def test_failed_state(self) -> None:
        with sqlite_session() as db:
            seed(db, status_a="failed")
            out = self._context(db)
            self.assertEqual(out["source_status"], "failed")
            self.assertFalse(out["capabilities"]["factual_audit"])
            self.assertTrue(out["capabilities"]["rule_audit"])

    def test_unknown_bank(self) -> None:
        with sqlite_session() as db:
            with self.assertRaises(ToolInputError) as ctx:
                ai_mcp_tools.get_bank_ai_context(db, 999)
            self.assertEqual(ctx.exception.code, "BANK_NOT_FOUND")


class SearchToolTests(unittest.TestCase):
    def test_no_binding_returns_structured_unavailable_not_empty_results(self) -> None:
        """§8.3：空结果冒充"没有证据"是被点名禁止的。"""

        with sqlite_session() as db:
            db.add(QuestionBank(id=7, name="未绑定的库", sort_order=0, is_default=False))
            db.commit()
            out = ai_mcp_tools.search_bank_sources_tool(
                db, bank_id=7, query="牛顿", mode="keyword", top_k=8
            )
            self.assertIn("unavailable", out)
            self.assertEqual(out["results"], [])
            self.assertEqual(
                out["unavailable"]["code"], ai_search.BANK_SOURCE_NOT_CONFIGURED
            )
            self.assertEqual(out["unavailable"]["status"], "none")

    def test_keyword_search_returns_hits_with_locator(self) -> None:
        with sqlite_session() as db:
            seed(db)
            out = ai_mcp_tools.search_bank_sources_tool(
                db, bank_id=BANK_A, query="牛顿", mode="keyword", top_k=8
            )
            self.assertNotIn("unavailable", out)
            chunk_ids = [hit["chunk_id"] for hit in out["results"]]
            self.assertIn(101, chunk_ids)
            first = out["results"][0]
            self.assertIn("locator", first)
            self.assertIn("excerpt", first)

    def test_empty_query_is_rejected_never_full_table_scan(self) -> None:
        with sqlite_session() as db:
            seed(db)
            for bad in ("", "   ", "。．、"):
                with self.subTest(bad=bad):
                    with self.assertRaises(ToolInputError) as ctx:
                        ai_mcp_tools.search_bank_sources_tool(
                            db, bank_id=BANK_A, query=bad, mode="keyword", top_k=8
                        )
                    self.assertEqual(ctx.exception.code, "INVALID_QUERY")

    def test_unknown_bank_raises_not_found(self) -> None:
        with sqlite_session() as db:
            with self.assertRaises(ToolInputError) as ctx:
                ai_mcp_tools.search_bank_sources_tool(
                    db, bank_id=999, query="x", mode="keyword", top_k=8
                )
            self.assertEqual(ctx.exception.code, "BANK_NOT_FOUND")


class ReadChunksTests(unittest.TestCase):
    def test_read_in_scope_chunks_in_given_order(self) -> None:
        with sqlite_session() as db:
            seed(db)
            out = ai_mcp_tools.read_source_chunks(
                db, bank_id=BANK_A, chunk_ids=[102, 101]
            )
            self.assertEqual([c["chunk_id"] for c in out["chunks"]], [102, 101])
            self.assertEqual(out["out_of_scope_chunk_ids"], [])
            self.assertEqual(out["chunks"][0]["locator"], {"page": 2})

    def test_more_than_twenty_is_rejected(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(ToolInputError) as ctx:
                ai_mcp_tools.read_source_chunks(
                    db, bank_id=BANK_A, chunk_ids=list(range(1, 22))
                )
            self.assertEqual(ctx.exception.code, "CHUNK_BATCH_TOO_LARGE")

    def test_out_of_bank_chunks_are_not_probed_via_error_difference(self) -> None:
        """AC-AI-18：跨题库与不存在的 chunk 对外是**同一种**结果，
        不给"这个 ID 存在但属于别的库"这类探测信号。"""

        with sqlite_session() as db:
            seed(db)
            out = ai_mcp_tools.read_source_chunks(
                db, bank_id=BANK_A, chunk_ids=[101, 201, 99999]
            )
            # 201 属于 BANK_B 的版本 22，99999 根本不存在 —— 都是 out_of_scope。
            self.assertEqual(out["out_of_scope_chunk_ids"], [201, 99999])
            self.assertEqual([c["chunk_id"] for c in out["chunks"]], [101])

    def test_bank_without_binding_returns_unavailable(self) -> None:
        with sqlite_session() as db:
            db.add(QuestionBank(id=7, name="空库", sort_order=0, is_default=False))
            db.commit()
            out = ai_mcp_tools.read_source_chunks(
                db, bank_id=7, chunk_ids=[101]
            )
            self.assertEqual(out["chunks"], [])
            self.assertEqual(
                out["unavailable"]["code"], ai_search.BANK_SOURCE_NOT_CONFIGURED
            )

    # ---- Q55/AUD-AI-05：按 ID 读取必须遵循与检索相同的可用范围 ----

    def test_deactivated_binding_blocks_chunk_reads(self) -> None:
        """停用一份资料必须**立刻**阻止 Agent 读它，而不能只是让检索看不见。"""

        with sqlite_session() as db:
            seed(db)
            binding = (
                db.query(BankSourceVersion)
                .filter(
                    BankSourceVersion.bank_id == BANK_A,
                    BankSourceVersion.source_version_id == 11,
                )
                .one()
            )
            binding.is_active = False
            db.commit()

            out = ai_mcp_tools.read_source_chunks(db, bank_id=BANK_A, chunk_ids=[101])
            self.assertEqual(out["chunks"], [], "停用后不该再读得到正文")
            self.assertEqual(out["out_of_scope_chunk_ids"], [])
            self.assertEqual(out["unavailable"]["status"], ai_search.SOURCE_NONE)

    def test_not_ready_version_blocks_chunk_reads(self) -> None:
        """处理中/失败的版本即使**还留着旧 chunk**，也不能被读出去。"""

        cases = (
            ("extracting", ai_search.SOURCE_PROCESSING),
            ("indexing", ai_search.SOURCE_PROCESSING),
            ("failed", ai_search.SOURCE_FAILED),
            ("stale", ai_search.SOURCE_STALE),
        )
        for status, expected in cases:
            with self.subTest(status=status), sqlite_session() as db:
                seed(db, status_a=status)
                out = ai_mcp_tools.read_source_chunks(
                    db, bank_id=BANK_A, chunk_ids=[101, 102]
                )
                self.assertEqual(out["chunks"], [])
                self.assertEqual(out["unavailable"]["status"], expected)

    def test_unavailable_payload_comes_from_the_shared_state_function(self) -> None:
        """越界/不可用的判定与检索共用 `bank_source_state()` —— 两处口径不会各漂各的。"""

        with sqlite_session() as db:
            seed(db, status_a="extracting")
            state = ai_search.bank_source_state(db, BANK_A)
            out = ai_mcp_tools.read_source_chunks(db, bank_id=BANK_A, chunk_ids=[101])
            self.assertEqual(out["unavailable"]["status"], state.status)
            self.assertEqual(out["unavailable"]["message"], state.message)

    def test_ready_binding_still_reads_normally(self) -> None:
        """收紧边界不能顺手把正常读取也关掉（回归保护）。"""

        with sqlite_session() as db:
            seed(db)
            out = ai_mcp_tools.read_source_chunks(db, bank_id=BANK_A, chunk_ids=[101])
            self.assertEqual([c["chunk_id"] for c in out["chunks"]], [101])
            self.assertNotIn("unavailable", out)

    def test_empty_chunk_ids_rejected(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(ToolInputError):
                ai_mcp_tools.read_source_chunks(db, bank_id=BANK_A, chunk_ids=[])

    def test_non_integer_chunk_id_rejected(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(ToolInputError):
                ai_mcp_tools.read_source_chunks(
                    db, bank_id=BANK_A, chunk_ids=["abc"]
                )


class WhitelistTests(unittest.TestCase):
    """AC-AI-17 的形状测试：白名单就是全部能力面。"""

    def test_tool_names_are_exactly_the_four_read_only_ones(self) -> None:
        self.assertEqual(
            set(ai_mcp_tools.TOOL_NAMES),
            {"resolve_bank", "get_bank_ai_context", "search_bank_sources",
             "read_source_chunks"},
        )

    def test_no_write_or_admin_tool_names(self) -> None:
        banned = ("create", "update", "delete", "approve", "reject", "submit",
                  "write", "sql", "exec")
        for name in ai_mcp_tools.TOOL_NAMES:
            with self.subTest(name=name):
                self.assertFalse(any(word in name.lower() for word in banned))


if __name__ == "__main__":
    unittest.main()
