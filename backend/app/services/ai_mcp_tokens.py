"""MCP 访问令牌的创建、校验、撤销与调用审计（`AiMcpIntegration.md` §5.9）。

设计取舍：

- **明文只在创建时返回一次。** 库里是 SHA-256 hex（`models/mcp_token.py`），
  丢库不丢凭据。没有「查看明文」的接口 —— 忘了就撤销重发。
- **校验用恒定时间比较。** 先按哈希查出候选行，再对请求头里的 Bearer 做
  同样的 SHA-256 比较；哈希列上有唯一索引，查询本身不分参与时序攻击。
- **审计写入绝不携带业务内容。** `record_audit()` 的入参只有调用者、工具名、
  资源 ID、状态、耗时与返回条数（AC-AI-19）。调用方想记 query 全文也记不了
  —— 这是把「审计不能变成第二份原文库」做成接口形状，而不是靠自觉。
- **没通过校验的调用者没有名字**（Q56/AUD-AI-06）。鉴权失败时审计里只写
  `ANONYMOUS_TOKEN_PREFIX`：请求里的 Bearer 可能是**任意人可控字符串**，
  把它截前 12 个字符存进审计表，等于让未认证的调用者往库里写内容，
  而且撤销/过期令牌的真实前缀也会就此留痕。只有**校验通过**之后，
  才允许记录库里那一行已知的 `token_prefix`。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.mcp_token import (
    DEFAULT_TOKEN_TTL_DAYS,
    MCP_SCOPES,
    McpAccessToken,
    McpAuditEvent,
    PREFIX_DISPLAY_CHARS,
    constant_time_equals,
    default_expiry,
    generate_token,
    hash_token,
)

#: 鉴权失败时写进审计的调用者标识。**固定串**，不含请求里的任何字节。
ANONYMOUS_TOKEN_PREFIX = "(anonymous)"

__all__ = [
    "ANONYMOUS_TOKEN_PREFIX",
    "MCP_SCOPES",
    "TokenAuthError",
    "create_token",
    "list_tokens",
    "revoke_token",
    "authenticate",
    "record_audit",
]


class TokenAuthError(RuntimeError):
    """令牌鉴权失败。``reason`` 是给审计事件与结构化响应用的稳定码。"""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


def create_token(
    db: Session,
    *,
    owner_admin_id: int,
    scope: str,
    expires_at: datetime | None | str = "default",
) -> tuple[str, McpAccessToken]:
    """创建令牌，返回 ``(明文, 行)``。明文只此一份。

    ``expires_at`` 的三态：``"default"``（不传）→ 30 天后过期；
    显式 ``datetime`` → 按给定时间；显式 ``None`` → 永不过期
    （把「这把钥匙不会过期」变成一个有意识的决定）。
    """

    if scope not in MCP_SCOPES:
        raise ValueError(f"未知 scope：{scope!r}（固定集合：{MCP_SCOPES}）")
    plaintext, token_hash, prefix = generate_token()
    if expires_at == "default":
        expiry = default_expiry()
    else:
        expiry = expires_at  # type: ignore[assignment]
    row = McpAccessToken(
        token_prefix=prefix,
        token_hash=token_hash,
        owner_admin_id=owner_admin_id,
        scope=scope,
        expires_at=expiry,
    )
    db.add(row)
    db.commit()
    return plaintext, row


def list_tokens(db: Session) -> list[McpAccessToken]:
    return list(
        db.scalars(select(McpAccessToken).order_by(McpAccessToken.created_at.desc()))
    )


def revoke_token(db: Session, token_id: int) -> McpAccessToken | None:
    """撤销令牌。行**不删除**（`revoked_at` 留痕，审计历史仍能对上号）。"""

    row = db.get(McpAccessToken, token_id)
    if row is None or row.revoked_at is not None:
        return None
    row.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return row


class TokenStillActiveError(RuntimeError):
    """物理删除被拒绝：令牌仍可用（未撤销且未过期）。"""


def is_token_usable(row: McpAccessToken, now: datetime | None = None) -> bool:
    if row.revoked_at is not None:
        return False
    if row.expires_at is not None and row.expires_at <= (now or datetime.now(timezone.utc)):
        return False
    return True


def purge_token(db: Session, token_id: int) -> McpAccessToken | None:
    """物理删除已撤销/已过期的令牌行。

    - 不存在 → 返回 None（路由转 404）；
    - 仍可用 → 抛 `TokenStillActiveError`（路由转 409），避免误删正在用的凭据；
    - 已撤销/已过期 → 物删。审计表外键均为 ON DELETE SET NULL，且审计事件自带
      `token_prefix`，删除后仍可按前缀追溯。
    """

    row = db.get(McpAccessToken, token_id)
    if row is None:
        return None
    if is_token_usable(row):
        raise TokenStillActiveError("令牌仍有效，请先撤销再删除")
    db.delete(row)
    db.commit()
    return row


def authenticate(db: Session, bearer: str | None) -> McpAccessToken:
    """校验 ``Authorization: Bearer <token>``，成功返回令牌行。

    失败抛 `TokenAuthError`，``reason`` 取四种稳定码之一：
    ``MALFORMED``（没带/格式不对）、``UNKNOWN``（哈希对不上）、
    ``REVOKED``、``EXPIRED``。**错误信息不回显令牌的任何部分** ——
    哪怕是前缀，防止把「这把钥匙长什么样」教给没有它的人。
    """

    if not bearer or not bearer.strip():
        raise TokenAuthError("MALFORMED", "缺少 Bearer 令牌")
    presented = bearer.strip()
    digest = hash_token(presented)
    row = db.scalars(
        select(McpAccessToken).where(McpAccessToken.token_hash == digest)
    ).first()
    if row is None or not constant_time_equals(row.token_hash, digest):
        raise TokenAuthError("UNKNOWN", "令牌无效")
    if row.revoked_at is not None:
        raise TokenAuthError("REVOKED", "令牌已被撤销")
    if not row.is_usable():
        raise TokenAuthError("EXPIRED", "令牌已过期")
    return row


def record_audit(
    db: Session,
    *,
    token_prefix: str,
    token_id: int | None,
    tool: str,
    status: str,
    duration_ms: int,
    result_count: int = 0,
    resource_id: str | None = None,
) -> None:
    """写一条调用审计。参数形状就是 AC-AI-19 的白名单 —— 想多记也塞不进来。

    `token_prefix` 只有两个合法来源（Q56/AUD-AI-06）：**校验通过之后**
    从库里的令牌行读到的 `token.token_prefix`，或鉴权失败时的
    `ANONYMOUS_TOKEN_PREFIX`。**不要**传请求头里那个 Bearer 的片段 ——
    那可能完全是调用者自己编的，等于让他往审计表里写内容。
    """

    if status not in ("ok", "denied", "error", "disabled"):
        raise ValueError(f"未知审计状态：{status!r}")
    db.add(
        McpAuditEvent(
            token_prefix=token_prefix[:PREFIX_DISPLAY_CHARS],
            token_id=token_id,
            tool=tool[:50],
            resource_id=(str(resource_id)[:64] if resource_id is not None else None),
            status=status,
            duration_ms=max(0, int(duration_ms)),
            result_count=max(0, int(result_count)),
        )
    )
    db.commit()


def touch_last_used(db: Session, token: McpAccessToken) -> None:
    """更新最后使用时间。失败不影响主流程（它只是展示字段）。"""

    try:
        token.last_used_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:  # noqa: BLE001 — 展示字段不值得让一次调用失败
        db.rollback()


def describe_ttl() -> str:
    return f"默认有效期 {DEFAULT_TOKEN_TTL_DAYS} 天"
