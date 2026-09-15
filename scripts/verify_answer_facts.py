"""Compare answer-facts aggregates with the legacy JSON implementation.

The command is read-only and is the OPT-11 / Review4 parity gate.  Exit status
is non-zero when any compared metric differs.

Default mode walks the global scope *and every current or historical bank ID*
(``Review4ConstructionPlan.md`` §6.1.1), because a global-only pass is exactly
what let the ``bank_id=553`` regression ship: the global aggregate matched
while three scoped ranking cards did not.  ``--bank-id`` narrows the run to a
single bank for targeted diagnosis.

Reports are bounded and safe to archive: they contain field paths, limited
entity IDs, list lengths and SHA-256 digests - never answers, tokens, passwords
or full username lists.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Final

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if not BACKEND_DIR.exists() and (Path("/app") / "app").exists():
    # The production image keeps backend sources at /app while maintenance
    # scripts are mounted separately for one-off read-only audits.
    BACKEND_DIR = Path("/app")
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.api.v1.analysis import (  # noqa: E402
    _collect_statistics,
    _compute_admin_dashboard,
    _compute_admin_dashboard_from_facts,
)
from app.api.v1.rankings import _build_rankings, _build_rankings_from_facts_v2  # noqa: E402
from app.api.v1.users import _compute_user_dashboard, _compute_user_dashboard_from_facts  # noqa: E402
from app.models.answer_fact import AnswerFact  # noqa: E402
from app.models.attempt import Attempt  # noqa: E402
from app.models.question_bank import QuestionBank  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.statistics_facts import collect_statistics_from_facts  # noqa: E402

# Report bounds.  ``--max-diffs`` only caps ``differences``; these caps keep the
# shape and the failing-scope list bounded too, so the archived report cannot
# grow with the data it is diagnosing (AUD5-05).  ``total_differences`` and
# ``match`` are still derived from every comparison, so truncation never turns a
# failure into a success.
SHAPE_MAX_KEYS: Final[int] = 20
SHAPE_MAX_DEPTH: Final[int] = 3
FAILED_SCOPE_LIMIT: Final[int] = 50
BANK_ID_SAMPLE_LIMIT: Final[int] = 10


def _normalise(stats: dict[str, Any]) -> dict[str, Any]:
    return {
        "total_count": {str(key): int(value) for key, value in stats["total_count"].items()},
        "correct_count": {str(key): int(value) for key, value in stats["correct_count"].items()},
        "type_stats": stats["type_stats"],
        "exam_attempts": int(stats["exam_attempts"]),
        "practice_items": int(stats["practice_items"]),
    }


def _jsonable(value: Any) -> Any:
    """Canonicalise SQL/JSON response values without logging payloads."""
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        items = [_jsonable(item) for item in value]
        if items and all(isinstance(item, dict) for item in items):
            for field in ("rank", "bank_id", "attempt_id"):
                if all(field in item for item in items):
                    return sorted(items, key=lambda item: (item[field] is None, item[field]))
        return items
    if isinstance(value, set):
        return sorted((_jsonable(item) for item in value), key=lambda item: str(item))
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _shape(value: Any, *, max_keys: int = SHAPE_MAX_KEYS, max_depth: int = SHAPE_MAX_DEPTH) -> Any:
    """Return bounded type/length information for a parity failure report.

    Both the key count and the nesting depth are capped.  An unbounded recursive
    shape would let one large response inflate the archived report and disclose
    an arbitrary number of field names, which ``--max-diffs`` does not limit
    because it only bounds the sample list (AUD5-05).
    """

    if max_depth <= 0:
        return f"<{type(value).__name__} depth limit>"
    if isinstance(value, dict):
        keys = sorted(value, key=str)[:max_keys]
        shaped = {
            str(key): _shape(value[key], max_keys=max_keys, max_depth=max_depth - 1) for key in keys
        }
        if len(value) > len(keys):
            shaped["__truncated_keys__"] = len(value) - len(keys)
        return shaped
    if isinstance(value, list):
        return {
            "list_length": len(value),
            "item_shape": (
                _shape(value[0], max_keys=max_keys, max_depth=max_depth - 1) if value else None
            ),
        }
    return type(value).__name__


def _differing_paths(left: Any, right: Any, prefix: str = "", limit: int = 12) -> list[str]:
    """Return bounded field paths whose values differ.

    Values themselves are never returned, only the path, so a report can be
    pasted into an issue without leaking usernames or answers.
    """

    paths: list[str] = []
    if len(paths) >= limit:
        return paths
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(set(left) | set(right), key=str):
            if len(paths) >= limit:
                break
            child = f"{prefix}.{key}" if prefix else str(key)
            if key not in left or key not in right:
                paths.append(child)
                continue
            paths.extend(_differing_paths(left[key], right[key], child, limit - len(paths)))
        return paths
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            paths.append(f"{prefix}.length")
        for index in range(min(len(left), len(right))):
            if len(paths) >= limit:
                break
            if left[index] != right[index]:
                paths.extend(_differing_paths(left[index], right[index], f"{prefix}[{index}]", limit - len(paths)))
        return paths
    if left != right:
        paths.append(prefix or "<root>")
    return paths


def _compact_diff(left: Any, right: Any) -> dict[str, Any] | None:
    left_value = _jsonable(left)
    right_value = _jsonable(right)
    if left_value == right_value:
        return None
    left_json = json.dumps(left_value, ensure_ascii=False, sort_keys=True)
    right_json = json.dumps(right_value, ensure_ascii=False, sort_keys=True)
    return {
        "legacy_sha256": hashlib.sha256(left_json.encode()).hexdigest(),
        "facts_sha256": hashlib.sha256(right_json.encode()).hexdigest(),
        "legacy_shape": _shape(left_value),
        "facts_shape": _shape(right_value),
        "differing_paths": _differing_paths(left_value, right_value),
    }


def _all_bank_ids(db: Any) -> list[int]:
    """Return every current and historical bank ID referenced by the data.

    Historical IDs matter: a bank that was deleted after its exams were
    submitted still has Attempt and AnswerFact snapshots pointing at it, and a
    scoped request for it must still reconcile.
    """

    ids: set[int] = set()
    for (value,) in db.query(QuestionBank.id).all():
        ids.add(int(value))
    for (value,) in (
        db.query(Attempt.bank_id_snapshot).filter(Attempt.bank_id_snapshot.isnot(None)).distinct().all()
    ):
        ids.add(int(value))
    for (value,) in (
        db.query(AnswerFact.bank_id_snapshot).filter(AnswerFact.bank_id_snapshot.isnot(None)).distinct().all()
    ):
        ids.add(int(value))
    return sorted(ids)


class _Reporter:
    """Collect differences while keeping the archived report bounded."""

    def __init__(self, max_diffs: int, max_failed_scopes: int = FAILED_SCOPE_LIMIT) -> None:
        self.max_diffs = max_diffs
        self.max_failed_scopes = max_failed_scopes
        self.total = 0
        self.samples: list[dict[str, Any]] = []
        self.failed_scopes: list[dict[str, Any]] = []
        # Every distinct failing scope is counted even after the emitted list is
        # capped, so the truncation flag is honest and the failure signal is not
        # diluted by the bound.
        self.distinct_failed_scopes = 0
        self._failed_scope_keys: set[tuple[tuple[str, str], ...]] = set()

    def add(self, record: dict[str, Any], scope_key: dict[str, Any]) -> None:
        self.total += 1
        if len(self.samples) < self.max_diffs:
            self.samples.append(record)
        identity = tuple(sorted((str(key), str(value)) for key, value in scope_key.items()))
        if identity not in self._failed_scope_keys:
            self._failed_scope_keys.add(identity)
            self.distinct_failed_scopes += 1
            if len(self.failed_scopes) < self.max_failed_scopes:
                self.failed_scopes.append(scope_key)

    @property
    def failed_scopes_truncated(self) -> bool:
        return self.distinct_failed_scopes > len(self.failed_scopes)


def _compare_scope(db: Any, bank_id: int | None, reporter: _Reporter) -> list[dict[str, Any]]:
    """Compare analysis and ranking cards for one bank scope."""

    differences: list[dict[str, Any]] = []
    scope_key = {"bank_id": bank_id}

    # Force the legacy implementation for the left-hand side even when a
    # deployment has already enabled the feature flag.
    settings.STATISTICS_FACT_READS = False
    legacy = _normalise(_collect_statistics(db, bank_id))
    facts = _normalise(collect_statistics_from_facts(db, bank_id))
    for metric in ("total_count", "correct_count", "type_stats", "exam_attempts", "practice_items"):
        if legacy[metric] != facts[metric]:
            differences.append(
                {
                    "scope": "analysis",
                    "bank_id": bank_id,
                    "metric": metric,
                    **_compact_diff(legacy[metric], facts[metric]),
                }
            )

    # Compare all six ranking cards.  Exam score cards come from Attempt scalar
    # columns so a submitted white paper is covered on both sides.
    legacy_rankings = _build_rankings(db, bank_id)
    settings.STATISTICS_FACT_READS = True
    facts_rankings = _build_rankings_from_facts_v2(db, bank_id)
    for card in ("total_score", "avg_score", "accuracy", "attempts", "supplements", "activity"):
        diff = _compact_diff(legacy_rankings.get(card), facts_rankings.get(card))
        if diff is not None:
            differences.append({"scope": "rankings", "bank_id": bank_id, "metric": card, **diff})

    settings.STATISTICS_FACT_READS = False
    for record in differences:
        reporter.add(record, scope_key)
    return differences


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bank-id",
        type=int,
        default=None,
        help="check only this bank; omit to check the global scope and every bank",
    )
    parser.add_argument("--max-diffs", type=int, default=100)
    args = parser.parse_args()
    if args.max_diffs < 1:
        parser.error("--max-diffs must be positive")

    reporter = _Reporter(args.max_diffs)
    with SessionLocal() as db:
        if args.bank_id is not None:
            bank_ids: list[int | None] = [args.bank_id]
        else:
            bank_ids = [None, *_all_bank_ids(db)]

        checked_scopes = ["analysis", "rankings"]

        for bank_id in bank_ids:
            _compare_scope(db, bank_id, reporter)

        # The admin dashboard aggregates every bank at once and takes no bank
        # parameter, so one comparison covers the global and per-bank sections
        # it returns internally.
        settings.STATISTICS_FACT_READS = False
        legacy_admin = _compute_admin_dashboard(db)
        settings.STATISTICS_FACT_READS = True
        facts_admin = _compute_admin_dashboard_from_facts(db)
        diff = _compact_diff(legacy_admin, facts_admin)
        if diff is not None:
            reporter.add({"scope": "admin-dashboard", **diff}, {"scope": "admin-dashboard"})
        checked_scopes.append("admin-dashboard")

        # User dashboards expose both the global totals and the per-bank
        # breakdown in a single response, so comparing the full response for
        # every user covers "global and per-bank personal dashboards" without
        # re-running the query once per bank.
        user_ids = [int(user_id) for (user_id,) in db.query(User.id).order_by(User.id).all()]
        for user_id in user_ids:
            settings.STATISTICS_FACT_READS = False
            legacy_user = _compute_user_dashboard(user_id, db)
            settings.STATISTICS_FACT_READS = True
            facts_user = _compute_user_dashboard_from_facts(user_id, db)
            diff = _compact_diff(legacy_user, facts_user)
            if diff is not None:
                reporter.add(
                    {"scope": "user-dashboard", "user_id": user_id, **diff},
                    {"scope": "user-dashboard", "user_id": user_id},
                )
        settings.STATISTICS_FACT_READS = False
        checked_scopes.append("user-dashboard")

    # The exit status is derived from every difference found, not from the
    # bounded sample, so reaching --max-diffs can never mask a failure.
    #
    # The checked-scope list is summarised rather than dumped: a production
    # database has hundreds of banks and an unbounded ID list would make the
    # archived report unreadable.  Failing banks are named individually in
    # ``failed_scopes``, which is itself capped - ``distinct_failed_scopes`` and
    # ``failed_scopes_truncated`` keep the count honest past the cap.
    bank_id_digest = hashlib.sha256(
        ",".join(str(bank_id) for bank_id in bank_ids).encode()
    ).hexdigest()
    report = {
        "match": reporter.total == 0,
        "total_differences": reporter.total,
        "scopes_checked": len(bank_ids),
        "bank_ids_sha256": bank_id_digest,
        "bank_ids_sample": bank_ids[:BANK_ID_SAMPLE_LIMIT],
        "failed_scopes": reporter.failed_scopes,
        "distinct_failed_scopes": reporter.distinct_failed_scopes,
        "failed_scopes_truncated": reporter.failed_scopes_truncated,
        "differences": reporter.samples,
        "differences_truncated": reporter.total > len(reporter.samples),
        "report_bounds": {
            "max_differences": reporter.max_diffs,
            "max_failed_scopes": reporter.max_failed_scopes,
            "shape_max_keys": SHAPE_MAX_KEYS,
            "shape_max_depth": SHAPE_MAX_DEPTH,
        },
        "checked_scopes": checked_scopes,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if reporter.total == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
