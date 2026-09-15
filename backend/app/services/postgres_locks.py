"""PostgreSQL advisory-lock namespaces for the R4 concurrency contracts.

PostgreSQL exposes two advisory-lock key spaces: a single ``bigint`` key and a
``(int4 namespace, int4 key)`` pair.  A bare key such as a user id lives in the
same space as *every* other module that locks a bare integer, so an unrelated
feature could silently block practice-session admission - or, worse, appear to
be serialized while it is not.  ``Review4ConstructionPlan.md`` §7.4 therefore
requires an explicit namespace (AC-REV4-20).

Every advisory lock in this project goes through :func:`acquire_advisory_xact_lock`
with a namespace declared in this module, which keeps the whole collision
surface visible in one file.
"""

from __future__ import annotations

from typing import Final

from sqlalchemy import text
from sqlalchemy.orm import Session

__all__ = [
    "PRACTICE_SESSION_LOCK_NAMESPACE",
    "ADVISORY_LOCK_NAMESPACES",
    "is_postgresql",
    "acquire_advisory_xact_lock",
]


def _namespace(token: str) -> int:
    """Pack a four-character ASCII token into a positive ``int4``.

    The value must stay inside PostgreSQL's ``int4`` range (1 .. 2 147 483 647)
    and must never be zero, so an accidental bare key cannot collide with a
    namespace by construction.
    """

    raw = token.encode("ascii")
    if len(raw) != 4:
        raise ValueError(f"advisory-lock namespace token must be 4 ASCII chars, got {token!r}")
    packed = 0
    for byte in raw:
        packed = (packed << 8) | byte
    return packed & 0x7FFF_FFFF


#: Serializes "expire stale rows -> count active rows -> insert session" for one
#: user in ``practice_sessions.create_practice_session``.  The token is read as
#: "PRCS" (pRactice session) so a raw lock dump is self-describing.
PRACTICE_SESSION_LOCK_NAMESPACE: Final[int] = _namespace("PRCS")

#: Read-only registry used by the R4 gates and by operators reading ``pg_locks``.
ADVISORY_LOCK_NAMESPACES: Final[dict[str, int]] = {
    "practice_session": PRACTICE_SESSION_LOCK_NAMESPACE,
}

#: The only call shape allowed to appear in application code.
_LOCK_SQL = "SELECT pg_advisory_xact_lock(:namespace, :key)"


def is_postgresql(db: Session) -> bool:
    """Return ``True`` when the session is bound to PostgreSQL.

    The lightweight doubles used by the unit tests have no bind or dialect, so
    they take the SQLite/legacy branch and never see an advisory-lock call.
    """

    bind = getattr(db, "bind", None)
    return getattr(getattr(bind, "dialect", None), "name", None) == "postgresql"


def acquire_advisory_xact_lock(db: Session, namespace: int, key: int) -> bool:
    """Take a transaction-scoped advisory lock on ``(namespace, key)``.

    The lock is released automatically when the surrounding transaction ends,
    so no caller ever has to unlock explicitly.  Returns ``False`` when the
    session is not PostgreSQL (the SQLite test doubles), which keeps every
    caller free of dialect checks.
    """

    if not is_postgresql(db):
        return False
    db.execute(text(_LOCK_SQL), {"namespace": int(namespace), "key": int(key)})
    return True
