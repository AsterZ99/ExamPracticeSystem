"""Construction helpers for the optional answer-facts dual-write path."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Literal

from sqlalchemy.orm import Session

from app.models.answer_fact import AnswerFact


def _has_answer(value: Any) -> bool:
    if isinstance(value, (list, tuple, set)):
        return bool(value)
    return value is not None and bool(str(value).strip())


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "y"}
    return bool(value)


def build_answer_facts(
    *,
    source_type: Literal["exam", "practice"],
    source_id: int,
    items: Iterable[dict[str, Any]],
    answered_at: datetime,
    user_id: int | None = None,
    username: str | None = None,
    exam_id: int | None = None,
    exam_name: str | None = None,
    bank_id: int | None = None,
    bank_name: str | None = None,
) -> list[AnswerFact]:
    """Build facts from immutable finalized snapshots.

    Unanswered exam items are omitted so unanswered questions cannot lower
    accuracy.  The source attempt/session remains the complete result record.
    """

    facts: list[AnswerFact] = []
    seen: set[int] = set()
    for item in items:
        try:
            question_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if question_id in seen or not _has_answer(item.get("user_answer")):
            continue
        question_type = str(item.get("type") or "unknown")
        is_correct = _as_bool(item.get("correct"))
        raw_max = item.get("score") or item.get("max_score")
        try:
            max_score = (
                int(raw_max)
                if raw_max is not None
                else (None if source_type == "practice" else 1)
            )
        except (TypeError, ValueError):
            max_score = None
        awarded_score = (
            (max_score if is_correct else 0)
            if max_score is not None
            else (1 if is_correct else 0)
        )
        facts.append(
            AnswerFact(
                source_type=source_type,
                source_id=source_id,
                user_id_snapshot=user_id,
                username_snapshot=username,
                exam_id_snapshot=exam_id,
                exam_name_snapshot=exam_name,
                bank_id_snapshot=item.get("bank_id", bank_id),
                bank_name_snapshot=item.get("bank_name", bank_name),
                question_id_snapshot=question_id,
                content_snapshot=item.get("content"),
                question_type=question_type,
                is_correct=is_correct,
                awarded_score=awarded_score,
                max_score=max_score,
                answered_at=answered_at,
            )
        )
        seen.add(question_id)
    return facts


def add_answer_facts(db: Session, facts: Iterable[AnswerFact]) -> int:
    """Attach facts to the caller's transaction; never commits independently."""

    rows = list(facts)
    for row in rows:
        db.add(row)
    return len(rows)
