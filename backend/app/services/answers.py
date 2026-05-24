import json
from typing import Any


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
    if question_type in {"single", "judge"}:
        return text.upper()
    return text


def is_correct_answer(user_answer: Any, correct_answer: Any, question_type: str) -> bool:
    return normalize_answer(user_answer, question_type) == normalize_answer(correct_answer, question_type)
