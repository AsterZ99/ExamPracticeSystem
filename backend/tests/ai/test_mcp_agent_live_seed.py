"""Q81/Q84：MCP 实测 harness 的定向清理 `purge_script_owned` 只动脚本自有数据。

`scripts/mcp_agent_live_test.py` 的 `seed()` 过去全表删除 `mcp_audit_events`
与 `mcp_access_tokens`，并覆盖固定 ID 题库的绑定 —— 共享测试库上其他运行
的令牌/审计会被误伤。整改后清理按**属主**定向：

- 令牌凭「harness 管理员属主 + `mcp_live_` 前缀标记」双条件认领（Q84：
  同名管理员签发给其他演练的令牌不再被误删）；
- 题库按名称前缀；候选链（citations → items → batches → runs）按引用
  依赖**先**于题目/题库清理（Q84：RESTRICT 外键不再阻断，run 不残留）。

本文件把「外部行不变」与「候选链清干净」钉成用例；真库（PostgreSQL）
车道在 `PurgeScriptOwnedPostgresTests` —— RESTRICT 外键只有在真库上
才真正强制（SQLite 不查），Q84 指定的复验必须过真库。
"""

from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.ai_audit import AiAuditRun, AiProposalBatch, AiProposalItem
from app.models.bank_source_version import BankSourceVersion
from app.models.mcp_token import McpAccessToken, McpAuditEvent
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.models.user import User

from .fixtures import sqlite_session
from .guard import AI_TEST_DATABASE_URL_ENV, require_ai_test_target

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

            # --- 脚本自有数据（harness 管理员 + 标记令牌 + 前缀题库） ---
            db.add(
                User(
                    id=harness.ADMIN_ID,
                    username=harness.HARNESS_ADMIN_USERNAME,
                    password_hash="x",
                    role="admin",
                )
            )
            own_token = self._token(
                db, prefix="mcp_live_own1", owner_id=harness.ADMIN_ID
            )
            own_audit = self._audit(db, prefix="mcp_live_own1")
            # Q84：同名管理员的**未标记**令牌（签发给其他演练的）不被误删。
            same_admin_token = self._token(
                db, prefix="mcpownext", owner_id=harness.ADMIN_ID
            )
            same_admin_audit = self._audit(db, prefix="mcpownext")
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
            same_admin_token_id = same_admin_token.id
            same_admin_audit_id = same_admin_audit.id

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
            # 同名管理员的未标记令牌/审计幸存（Q84 的属主边界）。
            self.assertIsNotNone(db.get(McpAccessToken, same_admin_token_id))
            self.assertIsNotNone(db.get(McpAuditEvent, same_admin_audit_id))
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

    def test_purge_clears_proposal_chain_before_questions(self) -> None:
        """Q84：题库下已有 run/批次/候选（甚至引用了题目）时，清理按
        引用依赖先清候选链，再删题目/题库 —— 不被 RESTRICT 外键阻断，
        旧 run 不残留为孤儿行。"""

        with sqlite_session() as db:
            db.add(
                User(
                    id=harness.ADMIN_ID,
                    username=harness.HARNESS_ADMIN_USERNAME,
                    password_hash="x",
                    role="admin",
                )
            )
            marked = self._token(
                db, prefix="mcp_live_chain", owner_id=harness.ADMIN_ID
            )
            self._bank(
                db, bank_id=7003,
                name=f"{harness.BANK_NAME_PREFIX} cafef00d",
            )
            db.flush()
            question_id = 7000 + 7003
            run = AiAuditRun(
                bank_id=7003,
                owner_token_id=marked.id,
                source_status="none",
            )
            db.add(run)
            db.flush()
            batch = AiProposalBatch(
                run_id=run.id, token_id=marked.id,
                idempotency_key="chain-batch", item_count=1,
            )
            db.add(batch)
            db.flush()
            item = AiProposalItem(
                batch_id=batch.id, run_id=run.id, bank_id=7003,
                question_id=question_id, kind="suspected_issue",
                agent_idempotency_key="chain-item-1",
            )
            db.add(item)
            db.commit()
            run_id = int(run.id)
            batch_id = int(batch.id)
            item_id = int(item.id)
            marked_id = int(marked.id)

            harness.purge_script_owned(
                db,
                admin_username=harness.HARNESS_ADMIN_USERNAME,
                bank_name_prefix=harness.BANK_NAME_PREFIX,
            )

            self.assertIsNone(db.get(AiProposalItem, item_id))
            self.assertIsNone(db.get(AiProposalBatch, batch_id))
            self.assertIsNone(db.get(AiAuditRun, run_id), "旧 run 不残留")
            self.assertIsNone(db.get(Question, question_id))
            self.assertIsNone(db.get(QuestionBank, 7003))
            self.assertIsNone(db.get(McpAccessToken, marked_id))


@unittest.skipUnless(
    os.getenv(AI_TEST_DATABASE_URL_ENV),
    f"设置 {AI_TEST_DATABASE_URL_ENV}（bash scripts/ai_test_env.sh url 的输出）后才会跑真库用例",
)
class PurgeScriptOwnedPostgresTests(unittest.TestCase):
    """Q84 在真 PostgreSQL 上复验：RESTRICT 外键强制、标记命名空间、
    同名管理员令牌边界 —— 静态推断在这里变成可执行证据。"""

    ADMIN_ID = 9877
    USERNAME = f"{harness.HARNESS_ADMIN_USERNAME}-pg-q84"
    BANK_ID = 9878
    QUESTION_ID = 9879
    MARKED_PREFIX = "mcp_live_pgq84"
    UNMARKED_PREFIX = "mcpxternal9"

    def setUp(self) -> None:
        require_ai_test_target()
        self.engine = create_engine(os.environ[AI_TEST_DATABASE_URL_ENV])

    def _pre_clean(self, db: Session) -> None:
        """上一次运行的残留（含崩溃遗留）先按同一套规则清掉，保证幂等。"""
        harness.purge_script_owned(
            db,
            admin_username=self.USERNAME,
            bank_name_prefix=harness.BANK_NAME_PREFIX,
        )
        db.query(McpAccessToken).filter(
            McpAccessToken.token_hash.in_(
                (f"hash-{self.MARKED_PREFIX}", f"hash-{self.UNMARKED_PREFIX}")
            )
        ).delete(synchronize_session=False)
        db.query(User).filter(User.username == self.USERNAME).delete(
            synchronize_session=False
        )
        db.commit()

    def test_purge_respects_marker_and_fk_chain_on_postgres(self) -> None:
        with Session(self.engine) as db:
            self._pre_clean(db)

            db.add(
                User(
                    id=self.ADMIN_ID, username=self.USERNAME,
                    password_hash="x", role="admin",
                )
            )
            db.flush()
            marked = McpAccessToken(
                token_prefix=self.MARKED_PREFIX,
                token_hash=f"hash-{self.MARKED_PREFIX}",
                owner_admin_id=self.ADMIN_ID, scope="sources:read",
            )
            unmarked = McpAccessToken(
                token_prefix=self.UNMARKED_PREFIX,
                token_hash=f"hash-{self.UNMARKED_PREFIX}",
                owner_admin_id=self.ADMIN_ID, scope="sources:read",
            )
            db.add_all([marked, unmarked])
            db.flush()
            db.add(
                QuestionBank(
                    id=self.BANK_ID,
                    name=f"{harness.BANK_NAME_PREFIX} pgq84",
                    sort_order=0, is_default=False,
                )
            )
            db.flush()
            db.add(
                Question(
                    id=self.QUESTION_ID, bank_id=self.BANK_ID, type="single",
                    content="题干", options={"A": "x"}, answer="A",
                )
            )
            run = AiAuditRun(
                bank_id=self.BANK_ID, owner_token_id=marked.id,
                source_status="none",
            )
            db.add(run)
            db.flush()
            batch = AiProposalBatch(
                run_id=run.id, token_id=marked.id,
                idempotency_key="pgq84-batch", item_count=1,
            )
            db.add(batch)
            db.flush()
            item = AiProposalItem(
                batch_id=batch.id, run_id=run.id, bank_id=self.BANK_ID,
                question_id=self.QUESTION_ID, kind="suspected_issue",
                agent_idempotency_key="pgq84-item-1",
            )
            db.add(item)
            db.add_all(
                [
                    McpAuditEvent(
                        token_prefix=self.MARKED_PREFIX, tool="resolve_bank",
                        status="ok", duration_ms=1, result_count=0,
                    ),
                    McpAuditEvent(
                        token_prefix=self.UNMARKED_PREFIX, tool="resolve_bank",
                        status="ok", duration_ms=1, result_count=0,
                    ),
                ]
            )
            db.commit()
            marked_id = int(marked.id)
            unmarked_id = int(unmarked.id)
            run_id = int(run.id)
            batch_id = int(batch.id)
            item_id = int(item.id)

            harness.purge_script_owned(
                db,
                admin_username=self.USERNAME,
                bank_name_prefix=harness.BANK_NAME_PREFIX,
            )

            # 标记令牌及其审计被清；同名管理员的未标记令牌/审计不动。
            self.assertIsNone(db.get(McpAccessToken, marked_id))
            self.assertIsNotNone(
                db.get(McpAccessToken, unmarked_id),
                "同名管理员的未标记令牌不被误删（真库 FK 强制下的属主边界）",
            )
            self.assertFalse(
                db.query(McpAuditEvent)
                .filter(McpAuditEvent.token_prefix == self.MARKED_PREFIX)
                .count()
            )
            self.assertTrue(
                db.query(McpAuditEvent)
                .filter(McpAuditEvent.token_prefix == self.UNMARKED_PREFIX)
                .count()
            )
            # 候选链按引用依赖清干净：RESTRICT 外键不再阻断，run 不残留。
            self.assertIsNone(db.get(AiProposalItem, item_id))
            self.assertIsNone(db.get(AiProposalBatch, batch_id))
            self.assertIsNone(db.get(AiAuditRun, run_id))
            self.assertIsNone(db.get(Question, self.QUESTION_ID))
            self.assertIsNone(db.get(QuestionBank, self.BANK_ID))

            # 收尾：把本测试引入的未标记令牌/审计/管理员清掉，不留共享库垃圾。
            db.query(McpAuditEvent).filter(
                McpAuditEvent.token_prefix == self.UNMARKED_PREFIX
            ).delete(synchronize_session=False)
            unmarked_row = db.get(McpAccessToken, unmarked_id)
            if unmarked_row is not None:
                db.delete(unmarked_row)
            db.query(User).filter(User.username == self.USERNAME).delete(
                synchronize_session=False
            )
            db.commit()


if __name__ == "__main__":
    unittest.main()
