import json
import re
from typing import Any

from sqlalchemy.dialects.postgresql import insert

from app.core.time import now_beijing


#: Canonical "true"/"false" synonyms for judge questions.  Kept here so grading
#: (`normalize_answer`), import/CRUD normalisation (`questions._normalize_answer`)
#: and every answer filter share one definition — previously each site carried
#: its own subset and `TRUE/是/1` could be graded wrong or filtered out.
JUDGE_TRUE_VALUES = ("正确", "对", "√", "✓", "✔", "T", "TRUE", "是", "Y", "YES", "1")
JUDGE_FALSE_VALUES = ("错误", "错", "×", "✗", "✘", "X", "F", "FALSE", "否", "N", "NO", "0")
_JUDGE_TRUE = {value.upper() for value in JUDGE_TRUE_VALUES}
_JUDGE_FALSE = {value.upper() for value in JUDGE_FALSE_VALUES}


def normalize_judge(value: Any) -> str | None:
    """Return ``"正确"``/``"错误"`` for a recognisable judge answer, else ``None``.

    Accepts the whole synonym family (``正确/对/√/✓/✔/T/TRUE/是/Y/YES/1`` and the
    false counterparts) case-insensitively for the ASCII members.  ``None`` means
    "not a recognised judge answer", so callers keep their own fallback instead
    of silently treating it as wrong.
    """

    if isinstance(value, bool):
        return "正确" if value else "错误"
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    key = text.upper()
    if key in _JUDGE_TRUE or text in _JUDGE_TRUE:
        return "正确"
    if key in _JUDGE_FALSE or text in _JUDGE_FALSE:
        return "错误"
    return None


class ChoiceAnswerValidationError(ValueError):
    """Raised when a choice answer cannot be represented by its options."""

    def __init__(self, message: str, *, code: str = "INVALID_CHOICE_ANSWER") -> None:
        super().__init__(message)
        self.code = code


def validate_choice_options(options: Any) -> list[str]:
    """Return clean choice options and reject empty/duplicate values.

    Choice answers are persisted as option text, so duplicate values (even
    when they differ only by case or surrounding whitespace) make grading
    ambiguous.  This validator is shared by manual CRUD and import paths.
    """

    if not isinstance(options, list):
        raise ChoiceAnswerValidationError(
            "选择题必须提供 options 选项",
            code="CHOICE_OPTIONS_REQUIRED",
        )
    cleaned = [str(option).strip() for option in options]
    if not cleaned or any(not option for option in cleaned):
        raise ChoiceAnswerValidationError(
            "选择题 options 不能为空",
            code="CHOICE_OPTIONS_REQUIRED",
        )
    folded = [option.casefold() for option in cleaned]
    if len(folded) != len(set(folded)):
        raise ChoiceAnswerValidationError(
            "选择题选项不能重复（忽略大小写后仍需唯一）",
            code="DUPLICATE_CHOICE_OPTIONS",
        )
    return cleaned


def _choice_answer_values(answer: Any, options: list[str]) -> list[Any]:
    """Parse structured and legacy comma-separated multiple answers."""

    if isinstance(answer, (list, tuple, set)):
        return list(answer)
    if not isinstance(answer, str):
        return [answer]

    text = answer.strip()
    if not text:
        return [text]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, list):
        return parsed
    if parsed is not None and not isinstance(parsed, (dict, list)):
        return [parsed]
    # An option may legitimately contain a comma.  Prefer an exact option
    # match before interpreting the string as a legacy delimited list.
    option_keys = {option.casefold() for option in options}
    if text.casefold() in option_keys:
        return [text]
    if re.search(r"[,，、]", text):
        return re.split(r"[,，、]", text)
    return [text]


def validate_choice_answer(question_type: str, options: Any, answer: Any) -> str:
    """Validate and canonicalise a single/multiple choice answer.

    The return value is suitable for the ``questions.answer`` text column:
    single answers are option text and multiple answers are a JSON array.
    """

    if question_type not in ("single", "multiple"):
        return str(answer).strip() if answer is not None else ""
    cleaned_options = validate_choice_options(options)
    by_key = {option.casefold(): option for option in cleaned_options}

    if question_type == "single":
        if isinstance(answer, (list, tuple, set)):
            raise ChoiceAnswerValidationError("单选题正确答案必须是单个选项")
        text = str(answer).strip() if answer is not None else ""
        if not text:
            raise ChoiceAnswerValidationError("单选题正确答案不能为空")
        canonical = by_key.get(text.casefold())
        if canonical is None:
            raise ChoiceAnswerValidationError("单选题正确答案必须属于 options")
        return canonical

    values = _choice_answer_values(answer, cleaned_options)
    if not values or any(str(value).strip() == "" for value in values):
        raise ChoiceAnswerValidationError("多选题正确答案不能为空")
    canonical_values: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value).strip()
        key = text.casefold()
        if key in seen:
            raise ChoiceAnswerValidationError("多选题正确答案不能重复")
        seen.add(key)
        canonical = by_key.get(key)
        if canonical is None:
            raise ChoiceAnswerValidationError("正确答案不属于 options：多选题答案必须全部属于 options")
        canonical_values.append(canonical)
    return json.dumps(canonical_values, ensure_ascii=False)


def _load_json(value: str) -> Any:
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return value


def _normalize_multiple_values(values: Any) -> list[str]:
    """Normalise multiple-choice values as a case-insensitive set.

    Empty values are discarded and duplicate selections are collapsed
    deliberately (rather than being split or compared positionally).  This
    makes structured arrays and legacy comma-separated strings follow the
    same deterministic grading rule.
    """
    if not isinstance(values, (list, tuple, set)):
        values = [values]
    unique: dict[str, None] = {}
    for item in values:
        text = str(item).strip()
        if text:
            unique.setdefault(text.upper(), None)
    return sorted(unique)


def normalize_answer(value: Any, question_type: str) -> Any:
    if value is None:
        return [] if question_type == "multiple" else ""

    if question_type == "multiple":
        parsed = _load_json(value) if isinstance(value, str) else value
        if isinstance(parsed, list):
            return _normalize_multiple_values(parsed)
        if isinstance(parsed, str):
            parts = [part for part in parsed.replace("，", ",").split(",") if part.strip()]
            if len(parts) > 1:
                return _normalize_multiple_values(parts)
            return _normalize_multiple_values([parsed])
        return _normalize_multiple_values([parsed])

    text = str(value).strip()
    if question_type == "judge":
        normalized = normalize_judge(text)
        if normalized is not None:
            return normalized
        return text.upper()
    if question_type == "single":
        return text.upper()
    return text


def is_correct_answer(user_answer: Any, correct_answer: Any, question_type: str) -> bool:
    return normalize_answer(user_answer, question_type) == normalize_answer(correct_answer, question_type)


STREAK_THRESHOLD = 3


def update_wrong_on_correct(user_id: int, question_id: int, wrong_record, _db_session):
    if wrong_record:
        wrong_record.streak = (wrong_record.streak or 0) + 1
        wrong_record.last_attempt = now_beijing()
        if wrong_record.streak >= STREAK_THRESHOLD:
            wrong_record.mastered = True


def update_wrong_on_incorrect(user_id: int, question_id: int, wrong_record, db_session):
    if wrong_record:
        wrong_record.wrong_count = (wrong_record.wrong_count or 0) + 1
        wrong_record.streak = 0
        wrong_record.mastered = False
        wrong_record.last_attempt = now_beijing()
    else:
        from app.models.wrong import Wrong
        now = now_beijing()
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
