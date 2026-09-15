"""One display-name rule for every statistical row (AC-REV4-13).

``Review4ConstructionPlan.md`` §7.1 fixes the rule:

* a live entity always renders its **current** name, so a rename is visible
  immediately and never splits or duplicates a statistical row;
* a deleted entity renders the snapshot taken from its **latest** event, with
  ties broken by the largest immutable row id and finally by the name itself,
  so the choice never depends on the order PostgreSQL returned rows in;
* a row that carries no immutable id gets the explicit fallback literal, never
  an empty string.

Both readers - the legacy JSON path and the answer-facts path - resolve names
through this module, which is what keeps their outputs identical while
``STATISTICS_FACT_READS`` is being flipped.

The two-phase API exists on purpose: every historical row must be observed
*before* any name is resolved, otherwise the result would depend on iteration
order again.  Callers therefore loop once to build the aggregates and observe
names, then loop a second time over the finished aggregates to stamp them.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Hashable

from app.services.statistical_identity import (
    HistoricalName,
    resolve_display_name,
    stable_bank_key,
    stable_user_key,
)

__all__ = [
    "USER_FALLBACK",
    "BANK_FALLBACK",
    "UserNames",
    "BankNames",
]

#: Literals are part of the API contract: the frontend renders them verbatim.
USER_FALLBACK = "已删除用户"
BANK_FALLBACK = "已删除题库"


class _Names:
    __slots__ = ("_live", "_historical", "_fallback")

    def __init__(self, live: Mapping[Hashable, Any] | None, fallback: str) -> None:
        self._live: dict[Hashable, str] = {
            key: str(name) for key, name in (live or {}).items() if name
        }
        self._historical = HistoricalName()
        self._fallback = fallback

    def observe(self, key: Hashable | None, name: Any, *, event_at: Any = None, row_id: Any = None) -> None:
        self._historical.consider(key, name, event_at=event_at, row_id=row_id)

    def name(self, key: Hashable | None) -> str:
        return resolve_display_name(self._live.get(key) if key is not None else None, self._historical, key, self._fallback)

    def __len__(self) -> int:
        return len(self._live) + len(self._historical)


class UserNames(_Names):
    """Resolve user display names from live rows plus observed snapshots."""

    def __init__(self, live: Mapping[Hashable, Any] | None = None) -> None:
        super().__init__(live, USER_FALLBACK)

    @staticmethod
    def key(
        user_id_snapshot: Any = None,
        user_id: Any = None,
        username_snapshot: Any = None,
    ) -> Hashable:
        return stable_user_key(user_id_snapshot, user_id, username_snapshot)

    def add_live_rows(self, rows: Iterable[tuple[Any, Any]]) -> int:
        """Record ``(user_id, username)`` pairs for the entities observed so far.

        Callers pass only the ids their aggregates actually produced, so the
        live-name lookup stays bounded by the result size instead of loading
        the whole user table.
        """

        added = 0
        for user_id, username in rows:
            if user_id is None or not username:
                continue
            self._live[stable_user_key(user_id)] = str(username)
            added += 1
        return added

    @classmethod
    def from_live_rows(cls, rows: Iterable[tuple[Any, Any]]) -> "UserNames":
        """Build the live map from ``(user_id, username)`` pairs."""

        names = cls()
        names.add_live_rows(rows)
        return names

    def observe_row(
        self,
        *,
        user_id_snapshot: Any = None,
        user_id: Any = None,
        username_snapshot: Any = None,
        event_at: Any = None,
        row_id: Any = None,
    ) -> Hashable:
        key = self.key(user_id_snapshot, user_id, username_snapshot)
        self.observe(key, username_snapshot, event_at=event_at, row_id=row_id)
        return key


class BankNames(_Names):
    """Resolve bank display names from live rows plus observed snapshots."""

    def __init__(self, live: Mapping[Hashable, Any] | None = None) -> None:
        super().__init__(live, BANK_FALLBACK)

    @staticmethod
    def key(bank_id_snapshot: Any = None, bank_id: Any = None) -> Hashable | None:
        return stable_bank_key(bank_id_snapshot, bank_id)

    def add_live_rows(self, rows: Iterable[tuple[Any, Any]]) -> int:
        added = 0
        for bank_id, name in rows:
            if bank_id is None or not name:
                continue
            self._live[int(bank_id)] = str(name)
            added += 1
        return added

    @classmethod
    def from_live_rows(cls, rows: Iterable[tuple[Any, Any]]) -> "BankNames":
        names = cls()
        names.add_live_rows(rows)
        return names

    def observe_row(
        self,
        *,
        bank_id_snapshot: Any = None,
        bank_id: Any = None,
        bank_name_snapshot: Any = None,
        event_at: Any = None,
        row_id: Any = None,
    ) -> Hashable | None:
        key = self.key(bank_id_snapshot, bank_id)
        self.observe(key, bank_name_snapshot, event_at=event_at, row_id=row_id)
        return key
