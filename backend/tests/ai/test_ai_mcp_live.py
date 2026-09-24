"""P3：MCP 令牌、审计与只读工具在**真 PostgreSQL** 上的行为。

为什么这些用例不能放 SQLite 车道：

- 外键行为是真条款：`mcp_audit_events.token_id` 的 `ON DELETE SET NULL`
  在 SQLite（外键默认关）上是**空操作**，验不到东西；
- `users` 外键、 CHECK 约束、唯一索引 —— P3 的安全语义大半落在
  数据库约束上，落到真库才算数；
- 工具 service 的范围查询走真库索引与真实计数。

默认**跳过**；设置 `AI_TEST_DATABASE_URL` 后执行（AC-AI-03 的守卫先跑）。
"""

from __future__ import annotations

import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from sqlalchemy import NullPool, create_engine, text
from sqlalchemy.orm import Session

from app.api import mcp as mcp_module
from app.models.bank_source_version import BankSourceVersion
from app.models.mcp_token import McpAccessToken, McpAuditEvent
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.models.user import User
from app.services import ai_audit, ai_mcp_tokens, ai_mcp_tools, ai_search
from app.services.ai_mcp_tokens import TokenAuthError

from .guard import AI_TEST_DATABASE_URL_ENV, require_ai_test_target

SKIP_REASON = (
    f"设置 {AI_TEST_DATABASE_URL_ENV}（bash scripts/ai_test_env.sh url 的输出）后才会跑真库用例"
)

BANK = 9101
ADMIN_ID = 9901

_MCP_TABLES = ("mcp_access_tokens", "mcp_audit_events")
_MCP_CONSTRAINTS = (
    "ck_mcp_access_tokens_scope",
    "ck_mcp_audit_events_status",
    "fk_mcp_access_tokens_owner_admin_id",
    "fk_mcp_audit_events_token_id",
)
_MCP_INDEXES = (
    "uq_mcp_access_tokens_hash",
    "ix_mcp_access_tokens_owner",
    "ix_mcp_audit_events_token",
    "ix_mcp_audit_events_created_at",
)


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class McpLiveBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        require_ai_test_target()
        cls.engine = create_engine(os.environ[AI_TEST_DATABASE_URL_ENV], poolclass=NullPool)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def _clean(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM mcp_audit_events"))
            connection.execute(text("DELETE FROM mcp_access_tokens"))
            connection.execute(text("DELETE FROM source_chunks WHERE id >= 92000"))
            connection.execute(
                text("DELETE FROM source_document_versions WHERE id >= 92000")
            )
            connection.execute(text("DELETE FROM source_documents WHERE id >= 92000"))
            connection.execute(
                text("DELETE FROM bank_source_versions WHERE bank_id IN (:a, :b)"),
                {"a": BANK, "b": 9102},
            )
            connection.execute(text("DELETE FROM questions WHERE id >= 93000"))
            connection.execute(
                text("DELETE FROM question_banks WHERE id IN (:a, :b)"),
                {"a": BANK, "b": 9102},
            )
            connection.execute(text("DELETE FROM users WHERE id = :u"), {"u": ADMIN_ID})

    def setUp(self) -> None:
        self._clean()

    def tearDown(self) -> None:
        self._clean()

    def _ensure_owner(self, db: Session) -> None:
        if db.get(User, ADMIN_ID) is None:
            db.add(
                User(
                    id=ADMIN_ID,
                    username="mcp-live-admin",
                    password_hash="x",
                    role="admin",
                )
            )
            db.commit()

    def _seed_bank(self, db: Session) -> None:
        self._ensure_owner(db)
        db.add(QuestionBank(id=BANK, name="MCP 真库测试题库", sort_order=0, is_default=False))
        # 无 relationship 的表同批 flush 排不出拓扑序（P2 真库车道的老坑）：
        # "questions" 按表名排序在 "question_banks" 之前，必须逐层 flush。
        db.flush()
        db.add(
            Question(
                id=93001, bank_id=BANK, type="single", content="题干",
                options={"A": "a", "B": "b"}, answer="A",
            )
        )
        db.add(SourceDocument(id=92001, title="真库资料"))
        db.flush()
        db.add(
            SourceDocumentVersion(
                id=92011, document_id=92001, version_number=1,
                original_filename="a.pdf", storage_key="k92011", sha256="h92011",
                mime_type="application/pdf", byte_size=1, status="ready",
            )
        )
        db.flush()
        db.add(
            BankSourceVersion(bank_id=BANK, source_version_id=92011,
                              is_active=True, priority=0)
        )
        db.add(
            SourceChunk(
                id=92051, source_version_id=92011, ordinal=0,
                content="真库上的原文块：牛顿第二定律。", content_hash="c92051",
                locator={"page": 1}, char_count=15,
            )
        )
        db.commit()


class McpSchemaLiveTests(McpLiveBase):
    def _scalar(self, sql: str, **params: object) -> object:
        with self.engine.begin() as connection:
            return connection.execute(text(sql), params).scalar_one()

    def test_tables_exist(self) -> None:
        for table in _MCP_TABLES:
            with self.subTest(table=table):
                self.assertEqual(
                    int(
                        self._scalar(
                            "select count(*) from information_schema.tables "
                            "where table_schema='public' and table_name=:t",
                            t=table,
                        )
                    ),
                    1,
                )

    def test_constraints_exist(self) -> None:
        for name in _MCP_CONSTRAINTS:
            with self.subTest(name=name):
                self.assertEqual(
                    int(
                        self._scalar(
                            "select count(*) from pg_constraint where conname=:n",
                            n=name,
                        )
                    ),
                    1,
                )

    def test_indexes_exist(self) -> None:
        for name in _MCP_INDEXES:
            with self.subTest(name=name):
                self.assertEqual(
                    int(
                        self._scalar(
                            "select count(*) from pg_indexes where indexname=:n",
                            n=name,
                        )
                    ),
                    1,
                )

    def test_duplicate_hash_is_rejected_by_unique_index(self) -> None:
        with Session(self.engine) as db:
            self._ensure_owner(db)
            db.add(
                McpAccessToken(
                    token_prefix="mcp_dup", token_hash="a" * 64,
                    owner_admin_id=ADMIN_ID, scope="sources:read",
                )
            )
            db.commit()
            db.add(
                McpAccessToken(
                    token_prefix="mcp_dup2", token_hash="a" * 64,
                    owner_admin_id=ADMIN_ID, scope="sources:read",
                )
            )
            with self.assertRaises(Exception):
                db.commit()

    def test_audit_token_id_set_null_on_token_delete(self) -> None:
        """审计事件必须在令牌行被物理删除后幸存（§5.9 的设计动机）。"""

        with Session(self.engine) as db:
            self._ensure_owner(db)
            _, row = ai_mcp_tokens.create_token(
                db, owner_admin_id=ADMIN_ID, scope="sources:read"
            )
            ai_mcp_tokens.record_audit(
                db, token_prefix=row.token_prefix, token_id=row.id,
                tool="resolve_bank", status="ok", duration_ms=3, result_count=1,
                resource_id=str(BANK),
            )
            token_id = row.id
            prefix = row.token_prefix
            db.delete(row)
            db.commit()
            event = db.query(McpAuditEvent).one()
            self.assertIsNone(event.token_id)
            self.assertEqual(event.token_prefix, prefix, "靠前缀仍能认出调用者")
            self.assertNotEqual(event.token_id, token_id)


class McpTokenChainLiveTests(McpLiveBase):
    def test_full_chain_create_authenticate_revoke(self) -> None:
        with Session(self.engine) as db:
            self._ensure_owner(db)
            plaintext, row = ai_mcp_tokens.create_token(
                db, owner_admin_id=ADMIN_ID, scope="sources:read"
            )
            self.assertNotIn(plaintext, str(row.token_hash))
            # 真库里的哈希与明文无关（不可逆推）。
            self.assertEqual(
                db.get(McpAccessToken, row.id).token_hash,
                ai_mcp_tokens.hash_token(plaintext),
            )
            authenticated = ai_mcp_tokens.authenticate(db, plaintext)
            self.assertEqual(authenticated.id, row.id)
            ai_mcp_tokens.revoke_token(db, row.id)
            with self.assertRaises(TokenAuthError) as ctx:
                ai_mcp_tokens.authenticate(db, plaintext)
            self.assertEqual(ctx.exception.reason, "REVOKED")

    def test_expired_token_is_rejected(self) -> None:
        with Session(self.engine) as db:
            self._ensure_owner(db)
            plaintext, _ = ai_mcp_tokens.create_token(
                db, owner_admin_id=ADMIN_ID, scope="sources:read",
                expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
            )
            with self.assertRaises(TokenAuthError) as ctx:
                ai_mcp_tokens.authenticate(db, plaintext)
            self.assertEqual(ctx.exception.reason, "EXPIRED")


def _live_token_id(db) -> int:
    """真库 FK 强制：run 的属主必须是真实令牌行，返回其 ID。"""

    _plaintext, row = ai_mcp_tokens.create_token(
        db, owner_admin_id=ADMIN_ID, scope="proposals:write", expires_at=None
    )
    return int(row.id)


class McpToolsLiveTests(McpLiveBase):
    def test_resolve_bank_reports_real_question_count(self) -> None:
        with Session(self.engine) as db:
            self._seed_bank(db)
            out = ai_mcp_tools.resolve_bank(db, "MCP 真库测试题库")
            self.assertEqual(out["status"], "unique")
            self.assertEqual(out["banks"][0]["question_count"], 1)

    def test_context_and_read_chunks_on_real_data(self) -> None:
        with Session(self.engine) as db:
            self._seed_bank(db)
            context = ai_mcp_tools.get_bank_ai_context(db, BANK)
            self.assertEqual(context["source_status"], "ready")
            self.assertTrue(context["capabilities"]["generate_explanation"])

            token_id = _live_token_id(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            chunks = ai_mcp_tools.read_source_chunks(
                db, run_id=run_id, token_id=token_id, chunk_ids=[92051]
            )
            self.assertEqual(chunks["out_of_scope_chunk_ids"], [])
            self.assertIn("牛顿第二定律", chunks["chunks"][0]["content"])

    def test_out_of_scope_chunk_on_real_fk_data(self) -> None:
        with Session(self.engine) as db:
            self._seed_bank(db)
            token_id = _live_token_id(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            out = ai_mcp_tools.read_source_chunks(
                db, run_id=run_id, token_id=token_id, chunk_ids=[92051, 1]
            )
            self.assertEqual(out["out_of_scope_chunk_ids"], [1])
            self.assertEqual(len(out["chunks"]), 1)

    def test_search_unavailable_shape_on_real_data(self) -> None:
        """ready 但没有向量（无 profile）→ hybrid 走关键词；语义腿缺 profile
        的降级语义已在 P2 验过，这里验 MCP 层拿到的最终形状不含异常泄漏。"""

        with Session(self.engine) as db:
            self._seed_bank(db)
            token_id = _live_token_id(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            out = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=run_id, token_id=token_id, query="牛顿", mode="keyword", top_k=8
            )
            self.assertNotIn("unavailable", out)
            self.assertEqual(out["results"][0]["chunk_id"], 92051)
            self.assertEqual(out["degraded"], False)

    def test_unbound_bank_search_is_structured_unavailable(self) -> None:
        with Session(self.engine) as db:
            self._seed_bank(db)
            db.add(
                QuestionBank(id=9102, name="未绑定的真库", sort_order=1, is_default=False)
            )
            db.commit()
            token_id = _live_token_id(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=9102)["run_id"]
            )
            out = ai_mcp_tools.search_bank_sources_tool(
                db, run_id=run_id, token_id=token_id, query="随便", mode="keyword", top_k=8
            )
            self.assertEqual(out["results"], [])
            self.assertEqual(
                out["unavailable"]["code"], ai_search.BANK_SOURCE_NOT_CONFIGURED
            )


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class McpAuditResilienceLiveTests(McpLiveBase):
    """Q69/TA-AI-05：工具把 PostgreSQL 事务打进 aborted 状态后的兜底行为。

    为什么必须在真库上跑：SQLite 没有"事务 aborted"语义 —— 一条语句失败
    并不会让后续语句全部报错，所以"审计沿用 aborted 会话会跟着失败"这个
    缺陷在 SQLite 车道上永远复现不出来。PostgreSQL 上不先 rollback，
    随后的审计 INSERT 会直接 `InFailedSqlTransaction`。
    """

    def test_a_sql_broken_tool_call_still_returns_structured_and_audited(self) -> None:
        with Session(self.engine) as db:
            self._ensure_owner(db)
            plaintext, _row = ai_mcp_tokens.create_token(
                db, owner_admin_id=ADMIN_ID, scope="sources:read"
            )
            body = {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "resolve_bank", "arguments": {"name_or_id": "x"}},
            }

            def abort_the_transaction(*args, **kwargs):
                # 模拟"工具查询触发 SQL 错误"：在 _call_tool 传进来的同一个
                # session 上执行一条必然被 PostgreSQL 拒绝的语句 —— 此刻事务
                # 进入 aborted 状态，之后任何 INSERT 不先 rollback 都会失败。
                for candidate in args:
                    if isinstance(candidate, Session):
                        candidate.execute(text("SELECT 1/0"))
                        break
                raise RuntimeError("boom")

            with mock.patch.object(
                ai_mcp_tools, "resolve_bank", side_effect=abort_the_transaction
            ):
                response = mcp_module._handle_payload(
                    db, plaintext, json.dumps(body).encode()
                )

            # 调用者拿到的是结构化 isError，不是 500，也不泄露异常消息。
            self.assertEqual(response.status_code, 200)
            payload = json.loads(response.body)
            result = payload["result"]
            self.assertTrue(result["isError"])
            self.assertEqual(
                result["structuredContent"]["error"]["code"], "INTERNAL_ERROR"
            )
            self.assertNotIn("boom", json.dumps(payload))

        # 审计在**同一会话**上落了库（先回滚 aborted 事务再写）——
        # 用独立连接复核，不依赖会话的收尾状态。
        with self.engine.begin() as connection:
            event = connection.execute(
                text("SELECT tool, status FROM mcp_audit_events ORDER BY id DESC LIMIT 1")
            ).one()
        self.assertEqual(event.tool, "resolve_bank")
        self.assertEqual(event.status, "error")


if __name__ == "__main__":
    unittest.main()
