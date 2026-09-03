import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.dialects.postgresql import insert


def _load_json(value: str) -> Any:
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return value


def normalize_answer(value: Any, question_type: str) -> Any:
    if value is None:
        return [] if question_type == "multiple" else ""

    if question_type == "multiple":
        parsed = _load_json(value) if isinstance(value, str) else value
        if isinstance(parsed, list):
            return sorted(str(item).strip().upper() for item in parsed if str(item).strip())
        if isinstance(parsed, str):
            parts = [part for part in parsed.replace("，", ",").split(",") if part.strip()]
            if len(parts) > 1:
                return sorted(part.strip().upper() for part in parts)
            return [parsed.strip().upper()] if parsed.strip() else []
        return [str(parsed).strip().upper()] if str(parsed).strip() else []

    text = str(value).strip()
    if question_type == "judge":
        normalized = text.upper()
        if normalized in {"正确", "对", "√", "T"}:
            return "正确"
        if normalized in {"错误", "错", "×", "F"}:
            return "错误"
        return normalized
    if question_type == "single":
        return text.upper()
    return text


def is_correct_answer(user_answer: Any, correct_answer: Any, question_type: str) -> bool:
    return normalize_answer(user_answer, question_type) == normalize_answer(correct_answer, question_type)


STREAK_THRESHOLD = 3


def update_wrong_on_correct(user_id: int, question_id: int, wrong_record, _db_session):
    if wrong_record:
        wrong_record.streak = (wrong_record.streak or 0) + 1
        wrong_record.last_attempt = datetime.now(timezone.utc)
        if wrong_record.streak >= STREAK_THRESHOLD:
            wrong_record.mastered = True


def update_wrong_on_incorrect(user_id: int, question_id: int, wrong_record, db_session):
    if wrong_record:
        wrong_record.wrong_count = (wrong_record.wrong_count or 0) + 1
        wrong_record.streak = 0
        wrong_record.mastered = False
        wrong_record.last_attempt = datetime.now(timezone.utc)
    else:
        from app.models.wrong import Wrong
        now = datetime.now(timezone.utc)
        statement = insert(Wrong).values(
            user_id=user_id,
            question_id=question_id,
            last_attempt=now,
            wrong_count=1,
            streak=0,
            mastered=False,
        ).on_conflict_do_update(
            index_elements=["user_id", "question_id"],
            set_={
                "wrong_count": Wrong.wrong_count + 1,
                "streak": 0,
                "mastered": False,
                "last_attempt": now,
            },
        )
        db_session.execute(statement)
