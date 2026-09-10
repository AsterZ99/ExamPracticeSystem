"""Shared timezone helpers for the application.

Database timestamps remain timezone-aware instants, while all user-facing
timestamps and operational logs use Beijing time explicitly.
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo


BEIJING_TZ = ZoneInfo("Asia/Shanghai")


def now_beijing() -> datetime:
    """Return the current instant represented in Beijing time."""

    return datetime.now(BEIJING_TZ)


def now_utc() -> datetime:
    """Return the current instant in UTC for protocol-only operations."""

    return datetime.now(timezone.utc)


def to_beijing(value: datetime | None) -> datetime | None:
    """Convert an aware datetime to Beijing time without changing its instant."""

    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=BEIJING_TZ)
    return value.astimezone(BEIJING_TZ)


def to_utc(value: datetime | None, *, naive_timezone=BEIJING_TZ) -> datetime | None:
    """Normalize a datetime to UTC; naïve user input is interpreted as Beijing time."""

    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=naive_timezone)
    return value.astimezone(timezone.utc)
