"""Backfill immutable bank identity on historical exam attempts.

The job is restartable and bounded by Attempt ID.  It prefers the current
exam/bank relation, then derives a single bank from the immutable question
snapshot.  Ambiguous or deleted-bank rows are left unchanged and reported;
the command never guesses and never rewrites score/answer payloads.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if not BACKEND_DIR.exists() and (Path("/app") / "app").exists():
    # The production image keeps backend sources at /app while maintenance
    # scripts live in /app/scripts; without this fallback the import below
    # raised ``ModuleNotFoundError: No module named 'app'`` (AUD7-02) and one
    # of the two backfills became unrunnable inside the backend container.
    BACKEND_DIR = Path("/app")
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal  # noqa: E402
from app.models.attempt import Attempt  # noqa: E402
from app.models.answer_fact import AnswerFact  # noqa: E402
from app.models.exam import Exam  # noqa: E402
from app.models.question_bank import QuestionBank  # noqa: E402


def _snapshot_bank(attempt: Attempt) -> tuple[int | None, str | None, str]:
    raw = attempt.question_snapshot if isinstance(attempt.question_snapshot, list) else []
    ids: set[int] = set()
    names: dict[int, str] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            bank_id = int(item["bank_id"])
        except (KeyError, TypeError, ValueError):
            continue
        ids.add(bank_id)
        name = item.get("bank_name")
        if isinstance(name, str) and name.strip():
            names[bank_id] = name.strip()
    if len(ids) != 1:
        return None, None, "missing" if not ids else "ambiguous"
    bank_id = next(iter(ids))
    return bank_id, names.get(bank_id), "snapshot"


def run(batch_size: int, after_id: int, dry_run: bool) -> dict[str, Any]:
    processed = updated = unresolved = last_id = 0
    unresolved_ids: list[dict[str, Any]] = []
    with SessionLocal() as db:
        while True:
            rows = (
                db.query(Attempt)
                .filter(Attempt.id > after_id)
                .order_by(Attempt.id.asc())
                .limit(batch_size)
                .all()
            )
            if not rows:
                break
            for attempt in rows:
                last_id = int(attempt.id)
                processed += 1
                if attempt.bank_id_snapshot is not None:
                    # A previous pass/migration may have filled the ID but
                    # not the historical name (common for deleted banks).
                    if attempt.bank_name_snapshot:
                        continue
                    fact_name = db.query(AnswerFact.bank_name_snapshot).filter(
                        AnswerFact.source_type == "exam",
                        AnswerFact.source_id == attempt.id,
                        AnswerFact.bank_id_snapshot == attempt.bank_id_snapshot,
                        AnswerFact.bank_name_snapshot.isnot(None),
                    ).order_by(AnswerFact.id.asc()).scalar()
                    bank_name = fact_name or db.query(QuestionBank.name).filter(
                        QuestionBank.id == attempt.bank_id_snapshot
                    ).scalar()
                    if bank_name:
                        updated += 1
                        if not dry_run:
                            attempt.bank_name_snapshot = bank_name
                    else:
                        unresolved += 1
                        if len(unresolved_ids) < 100:
                            unresolved_ids.append({"attempt_id": last_id, "reason": "missing_name"})
                    continue
                bank_id = bank_name = None
                source = "missing"
                if attempt.exam_id is not None:
                    exam_row = db.execute(
                        select(Exam.bank_id).where(Exam.id == attempt.exam_id)
                    ).scalar_one_or_none()
                    if exam_row is not None:
                        bank_id = int(exam_row)
                        bank_name = db.execute(
                            select(QuestionBank.name).where(QuestionBank.id == bank_id)
                        ).scalar_one_or_none()
                        source = "exam"
                if bank_id is None:
                    bank_id, bank_name, source = _snapshot_bank(attempt)
                if bank_id is None:
                    unresolved += 1
                    if len(unresolved_ids) < 100:
                        unresolved_ids.append({"attempt_id": last_id, "reason": source})
                    continue
                updated += 1
                if not dry_run:
                    attempt.bank_id_snapshot = bank_id
                    attempt.bank_name_snapshot = bank_name
            if not dry_run:
                db.commit()
            after_id = last_id
    return {
        "processed": processed,
        "updated": updated,
        "unresolved": unresolved,
        "last_id": last_id,
        "unresolved_ids": unresolved_ids,
        "dry_run": dry_run,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--after-id", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 5000:
        parser.error("--batch-size must be between 1 and 5000")
    if args.after_id < 0:
        parser.error("--after-id must be non-negative")
    report = run(args.batch_size, args.after_id, args.dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["unresolved"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
