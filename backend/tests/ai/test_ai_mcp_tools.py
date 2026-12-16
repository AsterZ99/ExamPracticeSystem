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
from app.services import ai_audit, ai_mcp_tools, ai_search
from app.services.ai_mcp_tools import ToolInputError
from sqlalchemy.orm import Session

from .fixtures import sqlite_session

BANK_A = 1
BANK_B = 2
TOKEN_ID = 1


def _run(db: Session, *, bank: int = BANK_A) -> int:
    """给测试开一次审计运行，返回 run_id（快照语义的入口）。"""

    return int(ai_audit.start_run(db, token_id=TOKEN_ID, bank_id=bank)["run_id"])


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
    """P4 起 search 以 run 快照为边界（§10.2 收紧，AC-AI-26）。"""

    def test_run_without_binding_returns_structured_unavailable(self) -> None:
        """§8.3：空结果冒充“没有证据”是被点名禁止的。"""

        with sqlite_session() as db:
            db.add(QuestionBank(id=7, name="未绑定的库", sort_order=0, is_default=False))
            db.commit()
            run_id = _run(db, bank=7)
            out = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=run_id, token_id=TOKEN_ID, query="牛顿", mode="keyword", top_k=8
            )
            self.assertIn("unavailable", out)
            self.assertEqual(out["results"], [])
            self.assertEqual(
                out["unavailable"]["code"], ai_search.BANK_SOURCE_NOT_CONFIGURED
            )
            self.assertEqual(out["unavailable"]["status"], "none")

    def test_unavailable_response_keeps_uniform_envelope(self) -> None:
        """Q133：失败分支也要有成功分支那套信封字段，`unavailable` 只是附加项。

        此前只有 `{unavailable, results, degraded}`，按统一结构解析的客户端
        取不到 bank_id/mode/degraded_reason。
        """

        with sqlite_session() as db:
            db.add(QuestionBank(id=7, name="未绑定的库", sort_order=0, is_default=False))
            db.commit()
            run_id = _run(db, bank=7)
            out = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=run_id, token_id=TOKEN_ID, query="牛顿", mode="keyword", top_k=8
            )
            self.assertLessEqual(
                {
                    "bank_id", "mode", "requested_mode", "degraded",
                    "degraded_reason", "source_status", "results", "unavailable",
                },
                set(out),
            )
            self.assertEqual(out["bank_id"], 7)
            self.assertEqual(out["mode"], "keyword")
            self.assertEqual(out["requested_mode"], "keyword")
            self.assertTrue(out["degraded"])
            self.assertEqual(out["degraded_reason"], out["unavailable"]["code"])

    def test_semantic_unavailable_keeps_uniform_envelope(self) -> None:
        """Q133：语义通道不可用时同样保持统一信封（不降级、不静默）。"""

        with sqlite_session() as db:
            seed(db)
            run_id = _run(db)
            out = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=run_id, token_id=TOKEN_ID, query="牛顿",
                mode="semantic", top_k=8,
            )
            self.assertIn("unavailable", out)
            self.assertEqual(out["mode"], "semantic")
            self.assertEqual(out["requested_mode"], "semantic")
            self.assertTrue(out["degraded"])
            self.assertEqual(out["degraded_reason"], out["unavailable"]["code"])
            self.assertEqual(out["results"], [])
            self.assertEqual(out["source_status"], "ready")

    def test_unknown_mode_is_rejected_as_invalid_input(self) -> None:
        with sqlite_session() as db:
            seed(db)
            run_id = _run(db)
            with self.assertRaises(ToolInputError) as ctx:
                ai_mcp_tools.search_bank_sources_tool(
                    db, run_id=run_id, token_id=TOKEN_ID, query="牛顿", mode="fuzzy"
                )
            self.assertEqual(ctx.exception.code, "INVALID_INPUT")

    def test_keyword_search_returns_hits_with_locator(self) -> None:
        with sqlite_session() as db:
            seed(db)
            run_id = _run(db)
            out = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=run_id, token_id=TOKEN_ID, query="牛顿", mode="keyword", top_k=8
            )
            self.assertNotIn("unavailable", out)
            chunk_ids = [hit["chunk_id"] for hit in out["results"]]
            self.assertIn(101, chunk_ids)
            first = out["results"][0]
            self.assertIn("locator", first)
            self.assertIn("excerpt", first)

    def test_results_outside_run_snapshot_are_filtered(self) -> None:
        """运行启动后才绑定/启用的资料，不能通过旧运行的检索看到（AC-AI-26）。"""

        with sqlite_session() as db:
            seed(db)
            run_id = _run(db)  # 快照只有版本 11
            db.add(
                SourceDocumentVersion(
                    id=33, document_id=1, version_number=2, original_filename="c.pdf",
                    storage_key="k33", sha256="h33", mime_type="application/pdf",
                    byte_size=1, status="ready",
                )
            )
            db.add(BankSourceVersion(bank_id=BANK_A, source_version_id=33, is_active=True, priority=1))
            db.add(
                SourceChunk(
                    id=103, source_version_id=33, ordinal=0,
                    content="牛顿第二定律的另一个表述。", content_hash="c103",
                    locator={"page": 1}, char_count=12,
                )
            )
            db.commit()
            out = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=run_id, token_id=TOKEN_ID, query="牛顿", mode="keyword", top_k=8
            )
            chunk_ids = [hit["chunk_id"] for hit in out["results"]]
            self.assertIn(101, chunk_ids)
            self.assertNotIn(103, chunk_ids, "快照外的命中必须被过滤")
            new_run_id = _run(db)  # 新运行拿到新快照
            out2 = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=new_run_id, token_id=TOKEN_ID, query="牛顿", mode="keyword", top_k=8
            )
            self.assertIn(103, [hit["chunk_id"] for hit in out2["results"]])

    def test_empty_query_is_rejected_never_full_table_scan(self) -> None:
        with sqlite_session() as db:
            seed(db)
            for bad in ("", "   ", "。．、"):
                with self.subTest(bad=bad):
                    with self.assertRaises(ToolInputError) as ctx:
                        ai_mcp_tools.search_bank_sources_tool(
                            db, run_id=1, token_id=TOKEN_ID, query=bad, mode="keyword", top_k=8
                        )
                    self.assertEqual(ctx.exception.code, "INVALID_QUERY")

    def test_unknown_run_is_not_found(self) -> None:
        with sqlite_session() as db:
            with self.assertRaises(ToolInputError) as ctx:
                ai_mcp_tools.search_bank_sources_tool(
                    db, run_id=999, token_id=TOKEN_ID, query="x", mode="keyword", top_k=8
                )
            self.assertEqual(ctx.exception.code, "RUN_NOT_FOUND")


class ReadChunksTests(unittest.TestCase):
    """P4 起 read 以 run 快照为边界（AC-AI-18/26）。"""

    def test_read_in_scope_chunks_in_given_order(self) -> None:
        with sqlite_session() as db:
            seed(db)
            run_id = _run(db)
            out = ai_mcp_tools.read_source_chunks(
                db, run_id=run_id, token_id=TOKEN_ID, chunk_ids=[102, 101]
            )
            self.assertEqual([c["chunk_id"] for c in out["chunks"]], [102, 101])
            self.assertEqual(out["out_of_scope_chunk_ids"], [])
            self.assertEqual(out["chunks"][0]["locator"], {"page": 2})

    def test_more_than_twenty_is_rejected(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(ToolInputError) as ctx:
                ai_mcp_tools.read_source_chunks(
                    db, run_id=1, token_id=TOKEN_ID, chunk_ids=list(range(1, 22))
                )
            self.assertEqual(ctx.exception.code, "CHUNK_BATCH_TOO_LARGE")

    def test_out_of_snapshot_chunks_are_not_probed_via_error_difference(self) -> None:
        """AC-AI-18：跨快照与不存在的 chunk 对外是**同一种**结果，
        不给“这个 ID 存在但属于别的库”这类探测信号。"""

        with sqlite_session() as db:
            seed(db)
            run_id = _run(db)  # 快照只有版本 11
            out = ai_mcp_tools.read_source_chunks(
                db, run_id=run_id, token_id=TOKEN_ID, chunk_ids=[101, 201, 99999]
            )
            # 201 属于版本 22（不在快照内），99999 根本不存在 —— 都是 out_of_scope。
            self.assertEqual(out["out_of_scope_chunk_ids"], [201, 99999])
            self.assertEqual([c["chunk_id"] for c in out["chunks"]], [101])

    def test_run_without_binding_returns_unavailable(self) -> None:
        with sqlite_session() as db:
            db.add(QuestionBank(id=7, name="空库", sort_order=0, is_default=False))
            db.commit()
            run_id = _run(db, bank=7)
            out = ai_mcp_tools.read_source_chunks(
                db, run_id=run_id, token_id=TOKEN_ID, chunk_ids=[101]
            )
            self.assertEqual(out["chunks"], [])
            self.assertEqual(
                out["unavailable"]["code"], ai_search.BANK_SOURCE_NOT_CONFIGURED
            )

    # ---- 快照语义：停用/未就绪只影响**之后**新开的运行 ----

    def test_deactivation_blocks_new_runs_not_the_running_snapshot(self) -> None:
        """停用一份资料：已启动的运行按快照仍可读（AC-AI-26），
        但停用后新开的运行快照为空 —— “停用必须挡住新访问”由新运行承接。"""

        with sqlite_session() as db:
            seed(db)
            run_id = _run(db)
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

            during = ai_mcp_tools.read_source_chunks(
                db, run_id=run_id, token_id=TOKEN_ID, chunk_ids=[101]
            )
            self.assertEqual([c["chunk_id"] for c in during["chunks"]], [101])

            after = ai_mcp_tools.read_source_chunks(
                db, run_id=_run(db), token_id=TOKEN_ID, chunk_ids=[101]
            )
            self.assertEqual(after["chunks"], [], "停用后新运行不该再读得到正文")
            self.assertEqual(
                after["unavailable"]["status"], ai_search.SOURCE_NONE
            )

    def test_not_ready_version_blocks_chunk_reads(self) -> None:
        """处理中/失败的版本即使**还留着旧 chunk**，启动的运行快照也是空的。"""

        cases = (
            ("extracting", ai_search.SOURCE_PROCESSING),
            ("indexing", ai_search.SOURCE_PROCESSING),
            ("failed", ai_search.SOURCE_FAILED),
            ("stale", ai_search.SOURCE_STALE),
        )
        for status, expected in cases:
            with self.subTest(status=status), sqlite_session() as db:
                seed(db, status_a=status)
                run_id = _run(db)
                out = ai_mcp_tools.read_source_chunks(
                    db, run_id=run_id, token_id=TOKEN_ID, chunk_ids=[101, 102]
                )
                self.assertEqual(out["chunks"], [])
                self.assertEqual(out["unavailable"]["status"], expected)

    def test_unavailable_payload_carries_the_run_snapshot_status(self) -> None:
        """unavailable 的状态来自运行启动时的快照，不是实时状态。"""

        with sqlite_session() as db:
            seed(db, status_a="extracting")
            run_id = _run(db)
            out = ai_mcp_tools.read_source_chunks(
                db, run_id=run_id, token_id=TOKEN_ID, chunk_ids=[101]
            )
            self.assertEqual(out["unavailable"]["status"], "processing")

    def test_ready_binding_still_reads_normally(self) -> None:
        """收紧边界不能顺手把正常读取也关掉（回归保护）。"""

        with sqlite_session() as db:
            seed(db)
            run_id = _run(db)
            out = ai_mcp_tools.read_source_chunks(
                db, run_id=run_id, token_id=TOKEN_ID, chunk_ids=[101]
            )
            self.assertEqual([c["chunk_id"] for c in out["chunks"]], [101])
            self.assertNotIn("unavailable", out)

    def test_empty_chunk_ids_rejected(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(ToolInputError):
                ai_mcp_tools.read_source_chunks(
                    db, run_id=1, token_id=TOKEN_ID, chunk_ids=[]
                )

    def test_non_integer_chunk_id_rejected(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(ToolInputError):
                ai_mcp_tools.read_source_chunks(
                    db, run_id=1, token_id=TOKEN_ID, chunk_ids=["abc"]
                )


class WhitelistTests(unittest.TestCase):
    """AC-AI-17 的形状测试（P4 收窄口径）：白名单就是全部能力面。

    暂存候选工具（submit_audit_proposals）可以有 —— 它只写审核暂存区；
    正式题目写入（create/update/delete）与审批（approve/reject）永远没有。
    """

    def test_tool_names_are_exactly_the_whitelist(self) -> None:
        self.assertEqual(
            set(ai_mcp_tools.TOOL_NAMES),
            {
                "resolve_bank",
                "get_bank_ai_context",
                "search_bank_sources",
                "read_source_chunks",
                "start_bank_audit",
                "get_audit_page",
                "validate_question_candidate",
                "submit_audit_proposals",
                "get_audit_status",
                "finish_bank_audit",
                "withdraw_audit_proposal",
            },
        )

    def test_no_formal_write_or_admin_tool_names(self) -> None:
        banned = ("create", "update", "delete", "approve", "reject", "sql", "exec")
        for name in ai_mcp_tools.TOOL_NAMES:
            with self.subTest(name=name):
                self.assertFalse(any(word in name.lower() for word in banned))

    def test_staging_tools_never_touch_formal_questions(self) -> None:
        """暂存链只有 submit；没有任何“接受/应用/发布候选”类工具。"""

        for name in ai_mcp_tools.TOOL_NAMES:
            self.assertNotIn("accept", name.lower())
            self.assertNotIn("apply", name.lower())
            self.assertNotIn("publish", name.lower())


if __name__ == "__main__":
    unittest.main()
