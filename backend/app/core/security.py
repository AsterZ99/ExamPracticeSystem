import logging
from datetime import datetime, timedelta, timezone

import jwt
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError as JWTError
from passlib.context import CryptContext
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core import maintenance

from app.core.config import settings
from app.core.database import get_db
from app.models.user import User

logger = logging.getLogger(__name__)
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_token(user_id: int, *, token_type: str = "access", token_version: int = 0) -> str:
    """Create a signed access/refresh token for one user session.

    ``token_version`` is deliberately embedded in both token types.  The
    version is checked against the database on every authenticated request,
    allowing password changes and administrator resets to revoke all existing
    sessions immediately.
    """
    if token_type not in {"access", "refresh"}:
        raise ValueError("unsupported token type")
    if token_version < 0:
        raise ValueError("token version must be non-negative")
    issued_at = datetime.now(timezone.utc)
    if token_type == "refresh":
        expire = issued_at + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    else:
        expire = issued_at + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "type": token_type,
        "exp": expire,
        "iat": issued_at,
        "ver": token_version,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_refresh_token(user_id: int, *, token_version: int = 0) -> str:
    return create_token(user_id, token_type="refresh", token_version=token_version)


def decode_token_payload(token: str, *, expected_type: str = "access") -> dict:
    """Decode and validate the structural contract of a JWT.

    Database-backed version validation is intentionally performed by
    ``get_authenticated_user`` (and the refresh endpoint), while this helper
    keeps all cryptographic/claim validation in one place.
    """
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") != expected_type:
            raise ValueError("unexpected token type")
        subject = payload.get("sub")
        if subject is None or isinstance(subject, bool):
            raise ValueError("missing subject")
        int(subject)
        issued_at = payload.get("iat")
        if not isinstance(issued_at, int) or isinstance(issued_at, bool):
            raise ValueError("missing issued-at claim")
        version = payload.get("ver")
        if not isinstance(version, int) or isinstance(version, bool) or version < 0:
            raise ValueError("missing token version")
        return payload
    except ExpiredSignatureError:
        logger.warning("JWT rejected: expired token (expected_type=%s)", expected_type)
    except (JWTError, TypeError, ValueError) as exc:
        logger.warning("JWT rejected: %s (expected_type=%s)", type(exc).__name__, expected_type)
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def decode_token(token: str, *, expected_type: str = "access") -> int:
    """Backward-compatible subject-only decoder for non-request callers."""
    payload = decode_token_payload(token, expected_type=expected_type)
    try:
        return int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        # ``decode_token_payload`` already validates this, but keep the public
        # contract defensive if a custom JWT backend changes its return type.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _invalid_token() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_authenticated_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Authenticate a request and enforce the server-side token version."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_token_payload(credentials.credentials)
    try:
        user_id = int(payload["sub"])
        token_version = int(payload["ver"])
    except (KeyError, TypeError, ValueError):
        raise _invalid_token()
    try:
        user = db.query(User).filter(User.id == user_id).first()
    except SQLAlchemyError as exc:
        # Q148：数据库恢复期间 public schema 会被 DROP/CREATE，认证查询会失败；
        # 此时返回 503，让管理页的恢复进度轮询知道是暂时态并继续重试。
        if maintenance.is_maintenance():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "DATABASE_UNAVAILABLE", "message": "数据库暂时不可用（恢复中），请稍后重试"},
            ) from exc
        # 非维护模式下查库失败是真正的缺陷：记录完整堆栈并按 500 抛出，
        # 不再伪装成“暂不可用”。
        logger.exception("认证查询数据库错误（非维护模式）")
        raise
    if user is None or (user.token_version or 0) != token_version:
        # Do not reveal whether an account was deleted or its sessions revoked.
        raise _invalid_token()
    return user


def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> int:
    return get_authenticated_user(credentials, db).id


def get_current_user(
    user: User = Depends(get_authenticated_user),
) -> User:
    return user


def require_password_ready(user: User = Depends(get_authenticated_user)) -> User:
    """Gate business APIs until a forced first-login password change is done."""
    if user.must_change_password:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PASSWORD_CHANGE_REQUIRED",
                "message": "Please change your password before using this feature",
            },
        )
    return user


def get_ready_user_id(user: User = Depends(require_password_ready)) -> int:
    """Return an id for legacy handlers while enforcing password readiness."""
    return user.id


def require_admin(user: User = Depends(require_password_ready)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin only")
    return user


def require_self_or_admin(target_user_id: int, current_user: User) -> None:
    if current_user.role != "admin" and current_user.id != target_user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to access this user")
