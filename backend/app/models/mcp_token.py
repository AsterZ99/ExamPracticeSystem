"""MCP 访问令牌与调用审计（`AiMcpIntegration.md` §5.9）。

两张表是一组：`mcp_access_tokens` 是「谁能进来」，`mcp_audit_events` 是
「进来之后干了什么」。§5.9 的硬要求：

- 令牌**只存 SHA-256 哈希**，明文只在创建响应里出现一次；
- `mcp_audit_events` 只记录调用者、工具名、资源 ID、状态、耗时和数据量，
  **不记录令牌、完整原文或题目答案**（AC-AI-19 的数据模型侧前提）。

P3 只使用 `sources:read` scope；`questions:read` / `proposals:write`
是 §5.9 定义的固定枚举，P4 的读题与候选提交落地时直接复用，
不需要再加迁移。
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped

from app.core.database import Base

#: §5.9 固定的 scope 集合。P3 只发 `sources:read`。
MCP_SCOPES: tuple[str, ...] = ("sources:read", "questions:read", "proposals:write")

#: 审计事件的状态枚举（与迁移 034 的 CHECK 一致）。
AUDIT_STATUSES: tuple[str, ...] = ("ok", "denied", "error", "disabled")

#: 明文令牌前缀。让运维在日志里一眼分辨出「这是 MCP 令牌」而不是别的密钥。
TOKEN_PREFIX_TAG = "mcp_"

#: 明文令牌里随机部分的天数 —— 256 bit 熵编码成 base64url 后的字符数。
_TOKEN_RANDOM_CHARS = 43

#: 列表识别用的前缀长度（含 `mcp_` 标签）。
PREFIX_DISPLAY_CHARS = 12

#: 令牌默认有效期。要发长期令牌必须显式传 ``expires_at=None``，
#: 把「这把钥匙不会过期」变成一个管理员有意识的决定而不是默认值。
DEFAULT_TOKEN_TTL_DAYS = 30


def hash_token(plaintext: str) -> str:
    """明文令牌 → SHA-256 hex。校验侧对请求头里的 Bearer 做同样的运算再比较。"""

    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def generate_token() -> tuple[str, str, str]:
    """生成一枚 256 bit 随机令牌。

    返回 ``(明文, 哈希, 展示前缀)``。明文只在创建响应里出现一次；
    前缀是明文开头 ``PREFIX_DISPLAY_CHARS`` 个字符，仅用于列表识别。
    """

    plaintext = TOKEN_PREFIX_TAG + secrets.token_urlsafe(33)[:_TOKEN_RANDOM_CHARS]
    return plaintext, hash_token(plaintext), plaintext[:PREFIX_DISPLAY_CHARS]


def constant_time_equals(left: str, right: str) -> bool:
    """恒定时间比较，避免哈希比较的时序侧信道。"""

    return secrets.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def _aware(moment: datetime) -> datetime:
    """把可能是 naive 的 datetime 统一按 UTC 解释。

    PostgreSQL 的 `timestamptz` 读回来是 aware 的，但 **SQLite 车道返回 naive**
    （`DateTime(timezone=True)` 在 SQLite 上只是存取约定，不带时区）。
    在比较的入口处归一化，两条车道行为一致。
    """

    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment


class McpAccessToken(Base):
    __tablename__ = "mcp_access_tokens"

    id: Mapped[int] = Column(BigInteger, primary_key=True, index=True)
    token_prefix: Mapped[str] = Column(String(32), nullable=False)
    token_hash: Mapped[str] = Column(String(64), nullable=False, unique=True)
    owner_admin_id: Mapped[int] = Column(
        BigInteger,
        ForeignKey("users.id", name="fk_mcp_access_tokens_owner_admin_id"),
        nullable=False,
    )
    scope: Mapped[str] = Column(String(50), nullable=False)
    #: 可空 = 永不过期（须显式选择）。
    expires_at: Mapped[datetime | None] = Column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = Column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = Column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "scope IN ('sources:read', 'questions:read', 'proposals:write')",
            name="ck_mcp_access_tokens_scope",
        ),
        Index("ix_mcp_access_tokens_owner", "owner_admin_id"),
    )

    def is_usable(self, *, now: datetime | None = None) -> bool:
        """未被撤销且未过期。过期判定用带时区的当前时间。"""

        moment = _aware(now or datetime.now(timezone.utc))
        if self.revoked_at is not None and _aware(self.revoked_at) <= moment:
            return False
        if self.expires_at is None:
            return True
        return moment < _aware(self.expires_at)


class McpAuditEvent(Base):
    __tablename__ = "mcp_audit_events"

    id: Mapped[int] = Column(BigInteger, primary_key=True, index=True)
    #: 令牌行被物理删除时审计事件保留（`SET NULL`），靠 `token_prefix` 认人。
    token_id: Mapped[int | None] = Column(
        BigInteger,
        ForeignKey(
            "mcp_access_tokens.id", name="fk_mcp_audit_events_token_id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    token_prefix: Mapped[str] = Column(String(32), nullable=False)
    tool: Mapped[str] = Column(String(50), nullable=False)
    resource_id: Mapped[str | None] = Column(String(64), nullable=True)
    status: Mapped[str] = Column(String(20), nullable=False)
    duration_ms: Mapped[int] = Column(Integer, nullable=False)
    #: 返回条数。**不是**内容 —— AC-AI-19 禁止把原文/答案写进审计。
    result_count: Mapped[int] = Column(Integer, nullable=False)
    created_at: Mapped[datetime] = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('ok', 'denied', 'error', 'disabled')",
            name="ck_mcp_audit_events_status",
        ),
        Index("ix_mcp_audit_events_token", "token_id"),
        Index("ix_mcp_audit_events_created_at", "created_at"),
    )


def default_expiry(now: datetime | None = None) -> datetime:
    """默认有效期：从当前时间起 30 天。"""

    moment = now or datetime.now(timezone.utc)
    return moment + timedelta(days=DEFAULT_TOKEN_TTL_DAYS)
