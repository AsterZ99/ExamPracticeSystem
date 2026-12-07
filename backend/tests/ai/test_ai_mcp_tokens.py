"""P3：MCP 令牌 service 的生成、校验、撤销与审计形状（§5.9；AC-AI-15、AC-AI-19）。

跑在 SQLite 内存库上 —— 这里验证的全是**逻辑**（哈希、恒定时间比较、
过期/撤销判定、审计参数白名单），不依赖 PostgreSQL 特性；
真库上的外键行为（审计事件 `SET NULL`）由 `test_ai_mcp_live.py` 覆盖。
"""

from __future__ import annotations

import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone

from app.models.mcp_token import (
    DEFAULT_TOKEN_TTL_DAYS,
    McpAuditEvent,
    McpAccessToken,
    hash_token,
)
from app.services import ai_mcp_tokens
from app.services.ai_mcp_tokens import TokenAuthError

from .fixtures import sqlite_session

NOW = datetime.now(timezone.utc)


class GenerateTests(unittest.TestCase):
    def test_token_shape(self) -> None:
        plaintext, digest, prefix = ai_mcp_tokens.generate_token()
        # mcp_ 标签 + 43 个 base64url 字符 = 256 bit 熵（§5.9「至少 256 位」）。
        self.assertTrue(plaintext.startswith("mcp_"))
        self.assertEqual(len(plaintext), 4 + 43)
        self.assertEqual(len(digest), 64, "SHA-256 hex")
        self.assertEqual(digest, hash_token(plaintext))
        self.assertEqual(prefix, plaintext[: ai_mcp_tokens.PREFIX_DISPLAY_CHARS])

    def test_tokens_are_unique(self) -> None:
        seen = {ai_mcp_tokens.generate_token()[1] for _ in range(50)}
        self.assertEqual(len(seen), 50)


class CreateTokenTests(unittest.TestCase):
    def test_default_ttl_is_thirty_days(self) -> None:
        with sqlite_session() as db:
            before = datetime.now(timezone.utc)
            _, row = ai_mcp_tokens.create_token(
                db, owner_admin_id=1, scope="sources:read"
            )
            assert row.expires_at is not None
            # SQLite 车道读回 naive datetime，统一去 tzinfo 再比（模型侧已归一化）。
            actual = row.expires_at
            if actual.tzinfo is None:
                actual = actual.replace(tzinfo=timezone.utc)
            # 断言落在 [before+30d, now+30d] 区间内（时钟开销留余量）。
            lower = before + timedelta(days=DEFAULT_TOKEN_TTL_DAYS)
            upper = datetime.now(timezone.utc) + timedelta(
                days=DEFAULT_TOKEN_TTL_DAYS
            )
            self.assertGreaterEqual(actual, lower)
            self.assertLessEqual(actual, upper)

    def test_never_expiring_token_must_be_explicit(self) -> None:
        with sqlite_session() as db:
            _, row = ai_mcp_tokens.create_token(
                db, owner_admin_id=1, scope="sources:read", expires_at=None
            )
            self.assertIsNone(row.expires_at)

    def test_unknown_scope_is_rejected(self) -> None:
        with sqlite_session() as db:
            with self.assertRaises(ValueError):
                ai_mcp_tokens.create_token(
                    db, owner_admin_id=1, scope="banks:write"
                )


class AuthenticateTests(unittest.TestCase):
    def _make(self, db, **kwargs: object) -> str:
        plaintext, _ = ai_mcp_tokens.create_token(
            db, owner_admin_id=1, scope="sources:read", **kwargs
        )
        return plaintext

    def test_valid_token_passes(self) -> None:
        with sqlite_session() as db:
            plaintext = self._make(db)
            # authenticate 收到的是已剥离 "Bearer " 的裸令牌（端点层负责剥离）。
            row = ai_mcp_tokens.authenticate(db, plaintext)
            self.assertEqual(row.token_hash, hash_token(plaintext))

    def test_missing_or_malformed_header(self) -> None:
        with sqlite_session() as db:
            for bearer in (None, "", "   "):
                with self.subTest(bearer=bearer):
                    with self.assertRaises(TokenAuthError) as ctx:
                        ai_mcp_tokens.authenticate(db, bearer)
                    self.assertEqual(ctx.exception.reason, "MALFORMED")

    def test_unknown_token(self) -> None:
        with sqlite_session() as db:
            self._make(db)
            with self.assertRaises(TokenAuthError) as ctx:
                ai_mcp_tokens.authenticate(db, "mcp_" + "A" * 43)
            self.assertEqual(ctx.exception.reason, "UNKNOWN")

    def test_revoked_token(self) -> None:
        with sqlite_session() as db:
            plaintext = self._make(db)
            row = ai_mcp_tokens.authenticate(db, plaintext)
            ai_mcp_tokens.revoke_token(db, row.id)
            with self.assertRaises(TokenAuthError) as ctx:
                ai_mcp_tokens.authenticate(db, plaintext)
            self.assertEqual(ctx.exception.reason, "REVOKED")

    def test_expired_token(self) -> None:
        with sqlite_session() as db:
            plaintext = self._make(db, expires_at=NOW - timedelta(seconds=1))
            with self.assertRaises(TokenAuthError) as ctx:
                ai_mcp_tokens.authenticate(db, plaintext)
            self.assertEqual(ctx.exception.reason, "EXPIRED")

    def test_revoking_twice_returns_none(self) -> None:
        with sqlite_session() as db:
            plaintext = self._make(db)
            row = ai_mcp_tokens.authenticate(db, plaintext)
            self.assertIsNotNone(ai_mcp_tokens.revoke_token(db, row.id))
            self.assertIsNone(ai_mcp_tokens.revoke_token(db, row.id))


class AuditShapeTests(unittest.TestCase):
    """AC-AI-19 的形状测试：审计事件里**没有**能装正文的地方。"""

    def test_record_only_whitelisted_fields(self) -> None:
        with sqlite_session() as db:
            plaintext, row = ai_mcp_tokens.create_token(
                db, owner_admin_id=1, scope="sources:read"
            )
            ai_mcp_tokens.record_audit(
                db,
                token_prefix=row.token_prefix,
                token_id=row.id,
                tool="search_bank_sources",
                status="ok",
                duration_ms=12,
                result_count=8,
                resource_id="3",
            )
            events = list(db.query(McpAuditEvent).all())
            self.assertEqual(len(events), 1)
            event = events[0]
            self.assertEqual(event.tool, "search_bank_sources")
            self.assertEqual(event.status, "ok")
            self.assertEqual(event.result_count, 8)
            self.assertEqual(event.resource_id, "3")
            # 审计行里连字段都没有的东西，就不可能被记进去。
            self.assertFalse(
                any(
                    name in McpAuditEvent.__table__.columns
                    for name in ("query", "content", "token_plain", "answer")
                )
            )

    def test_long_values_are_truncated_not_rejected(self) -> None:
        with sqlite_session() as db:
            plaintext, row = ai_mcp_tokens.create_token(
                db, owner_admin_id=1, scope="sources:read"
            )
            ai_mcp_tokens.record_audit(
                db,
                token_prefix=plaintext,  # 明文当 prefix 传（模拟调用方失误）
                token_id=row.id,
                tool="x" * 100,
                status="ok",
                duration_ms=1,
                resource_id="r" * 100,
            )
            event = db.query(McpAuditEvent).one()
            self.assertEqual(
                event.token_prefix, plaintext[: ai_mcp_tokens.PREFIX_DISPLAY_CHARS]
            )
            self.assertEqual(event.tool, "x" * 50)
            self.assertEqual(event.resource_id, "r" * 64)

    def test_bad_status_is_rejected(self) -> None:
        with sqlite_session() as db:
            _, row = ai_mcp_tokens.create_token(
                db, owner_admin_id=1, scope="sources:read"
            )
            with self.assertRaises(ValueError):
                ai_mcp_tokens.record_audit(
                    db,
                    token_prefix=row.token_prefix,
                    token_id=row.id,
                    tool="t",
                    status="leaked",
                    duration_ms=1,
                )

    def test_negative_counts_clamped(self) -> None:
        with sqlite_session() as db:
            _, row = ai_mcp_tokens.create_token(
                db, owner_admin_id=1, scope="sources:read"
            )
            ai_mcp_tokens.record_audit(
                db,
                token_prefix=row.token_prefix,
                token_id=row.id,
                tool="t",
                status="ok",
                duration_ms=-5,
                result_count=-3,
            )
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.duration_ms, 0)
            self.assertEqual(event.result_count, 0)


class TouchLastUsedTests(unittest.TestCase):
    def test_failure_does_not_break_caller(self) -> None:
        with sqlite_session() as db:
            _, row = ai_mcp_tokens.create_token(
                db, owner_admin_id=1, scope="sources:read"
            )
            with unittest.mock.patch.object(
                db, "commit", side_effect=RuntimeError("boom")
            ):
                # 不应抛异常 —— 它只是个展示字段。
                ai_mcp_tokens.touch_last_used(db, row)


class TokenPurgeTests(unittest.TestCase):
    """P1-1：purge_token 的三分支，SQLite 车道（naive datetime 归一化）。"""

    def _make_token(self, db, **kw):
        return ai_mcp_tokens.create_token(
            db=db, owner_admin_id=1, scope="sources:read", **kw
        )

    def test_purge_revoked_deletes(self):
        with sqlite_session() as db:
            plain, token = self._make_token(db)
            with self.assertRaises(ai_mcp_tokens.TokenStillActiveError):
                ai_mcp_tokens.purge_token(db, token.id)
            ai_mcp_tokens.revoke_token(db, token.id)
            row = ai_mcp_tokens.purge_token(db, token.id)
            self.assertIsNotNone(row, "已撤销令牌应可删除")
            self.assertIsNone(db.get(McpAccessToken, token.id))

    def test_purge_expired_deletes(self):
        with sqlite_session() as db:
            plain, token = self._make_token(db, expires_at=NOW - timedelta(days=1))
            row = ai_mcp_tokens.purge_token(db, token.id)
            self.assertIsNotNone(row, "已过期令牌应可删除")

    def test_purge_active_409(self):
        with sqlite_session() as db:
            plain, token = self._make_token(db, expires_at=NOW + timedelta(days=1))
            with self.assertRaises(ai_mcp_tokens.TokenStillActiveError):
                ai_mcp_tokens.purge_token(db, token.id)

    def test_is_token_usable_handles_naive_and_aware(self):
        with sqlite_session() as db:
            plain, token = self._make_token(db, expires_at=NOW + timedelta(days=1))
            db.expire_all()
            row = db.get(McpAccessToken, token.id)
            self.assertTrue(ai_mcp_tokens.is_token_usable(row),
                            "naive/aware 不可直接比较，必须走 is_usable 归一化")



if __name__ == "__main__":
    unittest.main()
