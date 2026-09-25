"""Q81：MCP 实测 harness 的定向清理 `purge_script_owned` 只动脚本自有数据。

`scripts/mcp_agent_live_test.py` 的 `seed()` 过去全表删除 `mcp_audit_events`
与 `mcp_access_tokens`，并覆盖固定 ID 题库的绑定 —— 共享测试库上其他运行
的令牌/审计会被误伤。整改后清理按**属主**定向：管理员用户名 +
题库名前缀。本文件把「外部行不变」钉成用例。
"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

from app.models.bank_source_version import BankSourceVersion
from app.models.mcp_token import McpAccessToken, McpAuditEvent
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.models.user import User

from .fixtures import sqlite_session

#: 从仓库根加载脚本模块（scripts/ 不是包）。
_SCRIPT = (
    Path(__file__).resolve().parents[3] / "scripts" / "mcp_agent_live_test.py"
)
_spec = importlib.util.spec_from_file_location("mcp_agent_live_test", _SCRIPT)
assert _spec is not None and _spec.loader is not None
harness = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(harness)


class PurgeScriptOwnedTests(unittest.TestCase):
    def _token(self, db, *, prefix: str, owner_id: int) -> McpAccessToken:
        row = McpAccessToken(
            token_prefix=prefix,
            token_hash=f"hash-{prefix}",
            owner_admin_id=owner_id,
            scope="sources:read",
        )
        db.add(row)
        db.flush()
        return row

    def _audit(self, db, *, prefix: str, tool: str = "resolve_bank") -> McpAuditEvent:
        row = McpAuditEvent(
            token_prefix=prefix, tool=tool, status="ok",
            duration_ms=1, result_count=1,
        )
        db.add(row)
        return row

    def _bank(self, db, *, bank_id: int, name: str, with_question: bool = True):
        db.add(QuestionBank(id=bank_id, name=name, sort_order=0, is_default=False))
        db.flush()
        if with_question:
            db.add(
                Question(
                    id=7000 + bank_id, bank_id=bank_id, type="single",
                    content="题干", options={"A": "x"}, answer="A",
                )
            )
        return db.get(QuestionBank, bank_id)

    def test_foreign_rows_survive_script_owned_rows_are_purged(self) -> None:
        with sqlite_session() as db:
            # --- 外部数据（其他工具 / 其他运行的） ---
            db.add(
                User(id=8801, username="other-tool-admin", password_hash="x", role="admin")
            )
            foreign_token = self._token(db, prefix="mcpforeign", owner_id=8801)
            foreign_audit = self._audit(db, prefix="mcpforeign")
            foreign_bank = self._bank(db, bank_id=7001, name="其他工具的题库")
            db.add(
                SourceDocument(id=7001, title="外部资料"),
                )
            db.flush()
            db.add(
                SourceDocumentVersion(
                    id=7002, document_id=7001, version_number=1,
                    original_filename="x.pdf", storage_key="kx", sha256="hx",
                    mime_type="application/pdf", byte_size=1, status="ready",
                )
            )
            db.flush()
            db.add(
                BankSourceVersion(
                    bank_id=7001, source_version_id=7002, is_active=True, priority=0
                )
            )
            db.add(
                SourceChunk(
                    id=7003, source_version_id=7002, ordinal=0, content="外部原文",
                    content_hash="cx", locator={"page": 1}, char_count=4,
                )
            )

            # --- 脚本自有数据（harness 管理员 + 前缀题库） ---
            db.add(
                User(
                    id=harness.ADMIN_ID,
                    username=harness.HARNESS_ADMIN_USERNAME,
                    password_hash="x",
                    role="admin",
                )
            )
            own_token = self._token(
                db, prefix="mcpowncol", owner_id=harness.ADMIN_ID
            )
            own_audit = self._audit(db, prefix="mcpowncol")
            own_bank = self._bank(
                db, bank_id=7002,
                name=f"{harness.BANK_NAME_PREFIX} deadbeef",
            )
            db.add(
                BankSourceVersion(
                    bank_id=7002, source_version_id=7002, is_active=True, priority=1
                )
            )
            db.commit()
            own_token_id = own_token.id
            own_audit_id = own_audit.id

            harness.purge_script_owned(
                db,
                admin_username=harness.HARNESS_ADMIN_USERNAME,
                bank_name_prefix=harness.BANK_NAME_PREFIX,
            )

            # 外部行全部幸存。
            self.assertIsNotNone(db.get(User, 8801))
            self.assertIsNotNone(db.get(McpAccessToken, foreign_token.id))
            self.assertIsNotNone(db.get(McpAuditEvent, foreign_audit.id))
            self.assertIsNotNone(db.get(QuestionBank, foreign_bank.id))
            self.assertIsNotNone(db.get(Question, 7000 + 7001))
            self.assertIsNotNone(
                db.get(BankSourceVersion, (7001, 7002))
            )
            self.assertIsNotNone(db.get(SourceChunk, 7003))
            # 脚本自有数据被清掉（管理员行保留，供下一轮复用）。
            self.assertIsNotNone(db.get(User, harness.ADMIN_ID))
            self.assertIsNone(db.get(McpAccessToken, own_token_id))
            self.assertIsNone(db.get(McpAuditEvent, own_audit_id))
            self.assertIsNone(db.get(QuestionBank, own_bank.id))
            self.assertIsNone(db.get(Question, 7000 + 7002))
            self.assertEqual(
                db.query(BankSourceVersion).filter(
                    BankSourceVersion.bank_id == 7002
                ).count(),
                0,
            )

    def test_purge_is_noop_without_script_data(self) -> None:
        """库里没有任何脚本自有数据时，清理是空操作 —— 外部行原样。"""

        with sqlite_session() as db:
            db.add(
                User(id=8801, username="other-tool-admin", password_hash="x", role="admin")
            )
            foreign_token = self._token(db, prefix="mcpforeign", owner_id=8801)
            foreign_bank = self._bank(db, bank_id=7001, name="别的题库")
            db.commit()
            harness.purge_script_owned(
                db,
                admin_username=harness.HARNESS_ADMIN_USERNAME,
                bank_name_prefix=harness.BANK_NAME_PREFIX,
            )
            self.assertIsNotNone(db.get(McpAccessToken, foreign_token.id))
            self.assertIsNotNone(db.get(QuestionBank, foreign_bank.id))


if __name__ == "__main__":
    unittest.main()
