"""Read-only audit for question data that can make grading ambiguous.

Run from ``backend`` with the normal application environment loaded::

    python ../scripts/audit_question_integrity.py

The script never updates the database and prints a JSON report.  The
read-only row check lives in ``backend/app/services/question_integrity.py``
so backend tests and the production package share the same validator.  It is
intentionally conservative: it reports suspicious rows for an administrator
to review rather than guessing or rewriting answers.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


from app.services.question_integrity import audit_question  # noqa: E402


def main() -> int:
    from app.core.database import SessionLocal
    from app.models.question import Question

    report: list[dict[str, Any]] = []
    with SessionLocal() as db:
        for question in db.query(Question).yield_per(1000):
            issue = audit_question(question)
            if issue:
                report.append(issue)

    issue_count = sum(1 for item in report if item.get("issues"))
    warning_count = sum(1 for item in report if item.get("warnings"))
    print(json.dumps({
        "question_count_with_issues": issue_count,
        "question_count_with_warnings": warning_count,
        "questions": report,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
