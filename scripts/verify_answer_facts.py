"""Compare answer-facts aggregates with the legacy JSON implementation.

The command is read-only and is intended for the OPT-11 parity gate.  It
prints aggregate counts and question IDs only; answer payloads are never
logged.  Exit status is non-zero when any compared metric differs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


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
from app.models.user import User  # noqa: E402
from app.services.statistics_facts import collect_statistics_from_facts  # noqa: E402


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
    }


def _shape(value: Any) -> Any:
    """Return bounded type/length information for a parity failure report."""
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return {"list_length": len(value), "item_shape": _shape(value[0]) if value else None}
    return type(value).__name__


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bank-id", type=int, default=None)
    parser.add_argument("--max-diffs", type=int, default=100)
    args = parser.parse_args()
    if args.max_diffs < 1:
        parser.error("--max-diffs must be positive")

    differences: list[dict[str, Any]] = []
    with SessionLocal() as db:
        # Force the legacy implementation for the left-hand side even when a
        # deployment has already enabled the feature flag.
        settings.STATISTICS_FACT_READS = False
        legacy = _normalise(_collect_statistics(db, args.bank_id))
        facts = _normalise(collect_statistics_from_facts(db, args.bank_id))
        for metric in ("total_count", "correct_count", "type_stats", "exam_attempts", "practice_items"):
            if legacy[metric] != facts[metric]:
                differences.append({"scope": "analysis", "metric": metric, "legacy": legacy[metric], "facts": facts[metric]})

        # Compare all six global ranking cards.  Exam score cards intentionally
        # come from Attempt scalar columns so white papers are covered.
        legacy_rankings = _build_rankings(db, args.bank_id)
        settings.STATISTICS_FACT_READS = True
        facts_rankings = _build_rankings_from_facts_v2(db, args.bank_id)
        for card in ("total_score", "avg_score", "accuracy", "attempts", "supplements", "activity"):
            diff = _compact_diff(legacy_rankings.get(card), facts_rankings.get(card))
            if diff is not None:
                differences.append({"scope": "rankings", "metric": card, **diff})

        settings.STATISTICS_FACT_READS = False
        legacy_admin = _compute_admin_dashboard(db)
        settings.STATISTICS_FACT_READS = True
        facts_admin = _compute_admin_dashboard_from_facts(db)
        diff = _compact_diff(legacy_admin, facts_admin)
        if diff is not None:
            differences.append({"scope": "admin-dashboard", **diff})

        # User dashboards are checked for every user ID, while response
        # payloads are canonicalised and never printed in full unless a
        # bounded diff is requested.
        user_ids = [int(user_id) for (user_id,) in db.query(User.id).order_by(User.id).all()]
        for user_id in user_ids:
            settings.STATISTICS_FACT_READS = False
            legacy_user = _compute_user_dashboard(user_id, db)
            settings.STATISTICS_FACT_READS = True
            facts_user = _compute_user_dashboard_from_facts(user_id, db)
            diff = _compact_diff(legacy_user, facts_user)
            if diff is not None:
                differences.append({"scope": "user-dashboard", "user_id": user_id, **diff})
            if len(differences) >= args.max_diffs:
                break
        settings.STATISTICS_FACT_READS = False
    differences = differences[: args.max_diffs]

    report = {
        "bank_id": args.bank_id,
        "match": not differences,
        "differences": differences,
        "legacy_question_count": len(legacy["total_count"]),
        "facts_question_count": len(facts["total_count"]),
        "checked_scopes": ["analysis", "rankings", "admin-dashboard", "user-dashboard"],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not differences else 2


if __name__ == "__main__":
    raise SystemExit(main())
