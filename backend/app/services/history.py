"""Helpers for reading immutable learning-history snapshots.

Learning statistics must describe what happened at submission time.  The
current question, bank, exam, and user rows are mutable (and may be deleted),
so API code should use these helpers instead of joining only live tables.
"""

from __future__ import annotations

from typing import Any, Iterable

from app.services.answers import is_correct_answer


def snapshot_map(snapshot: Any) -> dict[int, dict[str, Any]]:
    if not isinstance(snapshot, list):
        return {}
    result: dict[int, dict[str, Any]] = {}
    for item in snapshot:
        if not isinstance(item, dict):
            continue
        try:
            result[int(item["id"])] = item
        except (KeyError, TypeError, ValueError):
            continue
    return result


def answer_present(value: Any, question_type: str | None) -> bool:
    if value is None:
        return False
    if question_type == "multiple":
        if isinstance(value, list):
            return len(value) > 0
        return bool(str(value).strip())
    return bool(str(value).strip())


def record_user_id(record: Any) -> int | None:
    value = getattr(record, "user_id_snapshot", None)
    if value is not None:
        return int(value)
    value = getattr(record, "user_id", None)
    return int(value) if value is not None else None


def record_username(record: Any, fallback: str | None = None) -> str:
    value = getattr(record, "username_snapshot", None)
    if value:
        return str(value)
    return fallback or f"用户#{getattr(record, 'user_id', '未知')}"


def record_bank_id(record: Any, item: dict[str, Any] | None = None) -> int | None:
    if item and item.get("bank_id") is not None:
        return int(item["bank_id"])
    value = getattr(record, "bank_id", None)
    if value is not None:
        return int(value)
    value = getattr(record, "bank_id_snapshot", None)
    return int(value) if value is not None else None


def record_bank_name(record: Any, item: dict[str, Any] | None = None) -> str | None:
    if item and item.get("bank_name"):
        return str(item["bank_name"])
    value = getattr(record, "bank_name_snapshot", None)
    return str(value) if value else None


def iter_record_items(record: Any) -> Iterable[tuple[int, dict[str, Any], Any]]:
    """Yield ``(question_id, historical_question, submitted_answer)``.

    A snapshot contains unanswered exam questions too; callers that calculate
    answer accuracy should use ``answer_present`` to exclude those.  The
    fallback keeps old rows readable on a partially upgraded database.
    """

    answers = getattr(record, "answers", None) or {}
    if not isinstance(answers, dict):
        answers = {}
    snapshot = snapshot_map(getattr(record, "question_snapshot", None))
    ids: list[int] = []
    for item in snapshot.values():
        try:
            qid = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if qid not in ids:
            ids.append(qid)
    for raw_qid in answers:
        try:
            qid = int(raw_qid)
        except (TypeError, ValueError):
            continue
        if qid not in ids:
            ids.append(qid)

    for qid in ids:
        item = snapshot.get(qid, {"id": qid})
        yield qid, item, item.get("user_answer", answers.get(str(qid), answers.get(qid, "")))


def item_correct(item: dict[str, Any], user_answer: Any) -> bool:
    stored = item.get("correct")
    if isinstance(stored, bool):
        return stored
    question_type = item.get("type")
    answer = item.get("answer")
    if not isinstance(question_type, str) or answer is None:
        return False
    return is_correct_answer(user_answer, answer, question_type)


def historical_answered_items(record: Any) -> Iterable[tuple[int, dict[str, Any], Any, bool]]:
    for qid, item, user_answer in iter_record_items(record):
        if answer_present(user_answer, item.get("type")):
            yield qid, item, user_answer, item_correct(item, user_answer)
