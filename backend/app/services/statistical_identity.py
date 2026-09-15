"""Stable identity and deterministic display-name rules for statistics.

``Review4ConstructionPlan.md`` §7.1 freezes how a statistical row is attributed
to an entity:

* only the immutable ``*_id_snapshot`` columns may be used as a grouping key -
  a historical *name* must never split one entity into two rows;
* a live entity always shows its current name;
* a deleted entity shows the snapshot taken from its latest event, with ties
  broken by the largest immutable row id, so the result does not depend on the
  order PostgreSQL happened to return the rows in;
* a row with no immutable id at all gets an explicit anonymous key, so two
  unrelated unknown entities are not silently merged into one.

The module is deliberately free of ORM imports: dashboard and ranking builders
feed it already-projected ``GROUP BY`` tuples, which keeps the rules testable
without a database.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Hashable

__all__ = [
    "HistoricalName",
    "stable_bank_key",
    "stable_user_key",
    "resolve_display_name",
]


def _epoch(value: Any) -> float:
    """Return a comparable timestamp for a name tie-break.

    Only the *relative* order matters here.  Normalising to a float also keeps
    a timezone-aware value from ever being compared against a naive one, which
    would raise ``TypeError`` inside ``sorted``/``max``.
    """

    if isinstance(value, datetime):
        try:
            return value.timestamp()
        except (OverflowError, OSError, ValueError):
            return 0.0
    if isinstance(value, date):
        return float(value.toordinal())
    if isinstance(value, (int, float)):
        return float(value)
    return 0.0


class HistoricalName:
    """Resolve one historical display name per stable key, deterministically.

    ``consider`` is called once per ``GROUP BY`` row.  The winner for a key is
    the snapshot with the latest event timestamp; ties fall back to the largest
    row id, and the name itself is the final tie-break so the choice is total
    even when timestamps and ids are both missing or duplicated.
    """

    __slots__ = ("_best",)

    def __init__(self) -> None:
        self._best: dict[Hashable, tuple[tuple, str]] = {}

    def consider(
        self,
        key: Hashable | None,
        name: Any,
        *,
        event_at: Any = None,
        row_id: Any = None,
    ) -> None:
        if key is None or name is None:
            return
        text = str(name)
        if not text:
            return
        rank = (_epoch(event_at), int(row_id or 0), text)
        current = self._best.get(key)
        if current is None or rank > current[0]:
            self._best[key] = (rank, text)

    def get(self, key: Hashable | None) -> str | None:
        if key is None:
            return None
        found = self._best.get(key)
        return found[1] if found else None

    def __contains__(self, key: object) -> bool:
        return key in self._best

    def __len__(self) -> int:
        return len(self._best)


def stable_user_key(
    user_id_snapshot: Any,
    user_id: Any = None,
    username_snapshot: Any = None,
) -> Hashable:
    """Grouping key for one statistical row.

    ``user_id_snapshot`` is immutable and therefore canonical.  A legacy row
    that predates the snapshot column falls back to the live ``user_id``; only
    when both ids are missing does the username become an explicit anonymous
    key, which keeps distinct unknown users apart while still merging every
    nameless row into a single bucket.
    """

    for candidate in (user_id_snapshot, user_id):
        if candidate is not None:
            try:
                return ("user", int(candidate))
            except (TypeError, ValueError):
                continue
    if username_snapshot:
        return ("anonymous", str(username_snapshot))
    return ("anonymous", "")


def stable_bank_key(bank_id_snapshot: Any, bank_id: Any = None) -> Hashable | None:
    """Grouping key for a bank card, or ``None`` for the unknown-bank bucket."""

    for candidate in (bank_id_snapshot, bank_id):
        if candidate is not None:
            try:
                return int(candidate)
            except (TypeError, ValueError):
                continue
    return None


def resolve_display_name(
    live_name: Any,
    historical: HistoricalName | None,
    key: Hashable | None,
    fallback: str,
) -> str:
    """Apply the display-name precedence: live entity, then history, then text.

    ``fallback`` is a caller-supplied placeholder that must be an explicit,
    stable literal - never an empty string - so a deleted entity never renders
    as blank in the UI.
    """

    if live_name:
        return str(live_name)
    if historical is not None:
        chosen = historical.get(key)
        if chosen:
            return chosen
    return fallback
