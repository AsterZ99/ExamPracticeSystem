"""MCP 令牌管理 REST（`AiMcpIntegration.md` §11.1 的 P3 子集）。

三个接口，全部仅管理员 + 挂 `MCP_ENABLED` 闸门（理由见
`features.require_mcp_enabled`：关掉 MCP 之后就不应该还能发新钥匙）：

- `POST /mcp-tokens`：创建令牌。**明文只在这一次响应里出现**（§5.9），
  库里只有 SHA-256；忘了就撤销重发。
- `GET /mcp-tokens`：列表。只有前缀与元数据，永远没有明文。
- `DELETE /mcp-tokens/{id}`：撤销。行不物理删除（`revoked_at` 留痕，
  审计历史仍能对上号）。
- `DELETE /mcp-tokens/{id}/purge`：物理删除**已撤销/已过期**令牌；仍可用时
  返回 409 `TOKEN_STILL_ACTIVE`（必须先撤销，避免误删正在用的凭据）。
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.features import require_mcp_enabled
from app.core.security import require_admin
from app.models.mcp_token import MCP_SCOPES, McpAccessToken
from app.models.user import User
from app.services import ai_mcp_tokens

router = APIRouter(
    prefix="/mcp-tokens",
    tags=["mcp-tokens"],
    dependencies=[Depends(require_mcp_enabled)],
)


class McpTokenCreate(BaseModel):
    scope: str = Field(description=f"固定 scope 之一：{', '.join(MCP_SCOPES)}")
    #: 三态：不传 → 字符串哨兵 "default"（pydantic 不校验默认值）→ service 给
    #: 默认 30 天；显式 null → 永不过期；显式 datetime → 按给定时间。
    expires_at: datetime | None = Field(default="default")


class McpTokenCreated(BaseModel):
    token: str = Field(description="明文令牌，仅本次响应可见")
    id: int
    token_prefix: str
    scope: str
    expires_at: datetime | None
    created_at: datetime


class McpTokenOut(BaseModel):
    id: int
    token_prefix: str
    scope: str
    expires_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime

    @classmethod
    def of(cls, row: McpAccessToken) -> "McpTokenOut":
        return cls(
            id=row.id,
            token_prefix=row.token_prefix,
            scope=row.scope,
            expires_at=row.expires_at,
            revoked_at=row.revoked_at,
            last_used_at=row.last_used_at,
            created_at=row.created_at,
        )


@router.post("", response_model=McpTokenCreated, status_code=status.HTTP_201_CREATED)
def create_mcp_token(
    payload: McpTokenCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> McpTokenCreated:
    if payload.scope not in MCP_SCOPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_SCOPE",
                "message": f"scope 必须是 {', '.join(MCP_SCOPES)} 之一",
                "context": {"scope": payload.scope},
            },
        )
    plaintext, row = ai_mcp_tokens.create_token(
        db,
        owner_admin_id=admin.id,
        scope=payload.scope,
        expires_at=payload.expires_at,
    )
    return McpTokenCreated(
        token=plaintext,
        id=row.id,
        token_prefix=row.token_prefix,
        scope=row.scope,
        expires_at=row.expires_at,
        created_at=row.created_at,
    )


@router.get("", response_model=list[McpTokenOut])
def list_mcp_tokens(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> list[McpTokenOut]:
    return [McpTokenOut.of(row) for row in ai_mcp_tokens.list_tokens(db)]


@router.delete("/{token_id}/purge", status_code=status.HTTP_204_NO_CONTENT)
def purge_mcp_token(
    token_id: int,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> Response:
    """物理删除已撤销/已过期的令牌（审计事件按 token_prefix 仍可追溯）。"""

    try:
        row = ai_mcp_tokens.purge_token(db, token_id)
    except ai_mcp_tokens.TokenStillActiveError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "TOKEN_STILL_ACTIVE",
                "message": str(exc),
                "context": {"token_id": token_id},
            },
        ) from exc
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "TOKEN_NOT_FOUND",
                "message": "令牌不存在",
                "context": {"token_id": token_id},
            },
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{token_id}", response_model=McpTokenOut)
def revoke_mcp_token(
    token_id: int,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> McpTokenOut:
    row = ai_mcp_tokens.revoke_token(db, token_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "TOKEN_NOT_FOUND",
                "message": "令牌不存在或已撤销",
                "context": {"token_id": token_id},
            },
        )
    return McpTokenOut.of(row)
