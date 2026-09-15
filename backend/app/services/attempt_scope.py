"""Unified Attempt → question-bank attribution for statistics.

Both the legacy JSON implementation and the answer-facts implementation must
agree on which exams exist inside a bank.  They previously disagreed, which is
why a scoped ranking request could return different exam counts depending on
``STATISTICS_FACT_READS``:

* the legacy path decided an Attempt belonged to a bank by asking "does it
  contain an answered question from this bank", so a submitted white paper was
  dropped entirely;
* the facts path used the Attempt's immutable ``bank_id_snapshot``, so the same
  white paper was counted.

Frozen semantics (``Review4ConstructionPlan.md`` §4.1):

* an Attempt belongs to the bank recorded in its immutable ``bank_id_snapshot``;
  only legacy rows whose snapshot is still NULL fall back to the live
  ``Exam.bank_id``;
* a white paper is a real exam: it counts towards exam-level cards (exam count,
  total score, average score) and contributes nothing to answered-item metrics;
* ``activity`` is defined as answered items only and never grows because of a
  white paper.

The SQL condition below is the single source of truth for that attribution.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import and_, or_

from app.models.attempt import Attempt
from app.models.exam import Exam


def attempt_bank_condition(bank_id: int | None) -> Any | None:
    """Return the SQL condition scoping Attempts to ``bank_id``.

    ``None`` means "no scoping": the caller wants every submitted exam.
    Callers must ``outerjoin`` ``Exam`` on ``Attempt.exam_id`` so the legacy
    NULL-snapshot fallback can be evaluated.
    """

    if bank_id is None:
        return None
    return or_(
        Attempt.bank_id_snapshot == bank_id,
        and_(Attempt.bank_id_snapshot.is_(None), Exam.bank_id == bank_id),
    )


def scoped_attempt_ids_query(db: Any, bank_id: int | None) -> Any:
    """Return a query selecting the IDs of Attempts belonging to ``bank_id``.

    Only the primary key is projected, so callers that already hold ORM rows
    can scope them without loading the large ``answers``/``question_snapshot``
    JSON columns a second time.
    """

    query = db.query(Attempt.id).outerjoin(Exam, Attempt.exam_id == Exam.id)
    condition = attempt_bank_condition(bank_id)
    if condition is not None:
        query = query.filter(condition)
    return query


def scoped_attempt_count(db: Any, bank_id: int | None) -> int:
    """Return the number of submitted exams belonging to ``bank_id``."""

    return int(scoped_attempt_ids_query(db, bank_id).count())
