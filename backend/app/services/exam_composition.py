"""试卷组卷规则与预览凭证（从 `api.v1.exams` 拆出的独立业务规则）。

创建/编辑试卷共用的组卷约束（总分 100、库存校验、自动组卷数量搜索）与
组卷预览凭证的签发/校验都在这里。路由层只做参数解析、权限与响应。
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException, status
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.question import Question
from app.models.user import User

def _available_question_counts(db: Session, bank_id: int | None, question_types: list[str]) -> dict[str, int]:
    query = db.query(Question.type, func.count(Question.id)).filter(Question.type.in_(question_types))
    if bank_id is not None:
        query = query.filter(Question.bank_id == bank_id)
    return {question_type: int(count) for question_type, count in query.group_by(Question.type).all()}


def _composition_sections_payload(sections: list) -> list[dict[str, object]]:
    """Return a canonical representation used in preview-token claims."""
    return [
        {
            "question_type": str(section.question_type),
            "score_per_question": int(section.score_per_question),
        }
        for section in sections
    ]


def _composition_error(code: str, message: str, *, status_code: int = status.HTTP_400_BAD_REQUEST, context: dict | None = None) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message, "context": context or {}},
    )


def _create_composition_token(
    user: User,
    bank_id: int | None,
    sections: list,
    counts: list[int],
    available_counts: dict[str, int],
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "type": "composition_preview",
        "ver": int(user.token_version or 0),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),
        "bank_id": bank_id,
        "sections": _composition_sections_payload(sections),
        "counts": [int(value) for value in counts],
        "available_counts": {str(key): int(value) for key, value in available_counts.items()},
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def _resolve_composition_token(
    token: str | None,
    *,
    user: User,
    bank_id: int | None,
    sections: list,
    db: Session,
) -> list[tuple[object, int]]:
    """Validate a preview token and turn its persisted counts into sections."""
    if not token:
        raise _composition_error("PREVIEW_REQUIRED", "请先预览并确认自动组卷分布")
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except ExpiredSignatureError as exc:
        raise _composition_error("PREVIEW_EXPIRED", "组卷预览已过期，请重新预览") from exc
    except (InvalidTokenError, TypeError, ValueError) as exc:
        raise _composition_error("PREVIEW_INVALID", "组卷预览凭证无效，请重新预览") from exc

    if payload.get("type") != "composition_preview" or str(payload.get("sub")) != str(user.id):
        raise _composition_error("PREVIEW_INVALID", "组卷预览凭证与当前用户不匹配")
    try:
        token_version = int(payload.get("ver", -1))
    except (TypeError, ValueError) as exc:
        raise _composition_error("PREVIEW_INVALID", "组卷预览凭证已失效，请重新预览") from exc
    if token_version != int(user.token_version or 0):
        raise _composition_error("PREVIEW_INVALID", "组卷预览凭证已失效，请重新预览")
    if payload.get("bank_id") != bank_id:
        raise _composition_error("PREVIEW_INVALID", "题库配置已变化，请重新预览")

    expected_sections = _composition_sections_payload(sections)
    if payload.get("sections") != expected_sections:
        raise _composition_error("PREVIEW_INVALID", "题型或分值配置已变化，请重新预览")

    raw_counts = payload.get("counts")
    if not isinstance(raw_counts, list) or len(raw_counts) != len(sections):
        raise _composition_error("PREVIEW_INVALID", "组卷预览内容不完整，请重新预览")
    try:
        counts = [int(value) for value in raw_counts]
    except (TypeError, ValueError) as exc:
        raise _composition_error("PREVIEW_INVALID", "组卷预览内容不完整，请重新预览") from exc

    question_types = [section.question_type for section in sections]
    current_available = _available_question_counts(db, bank_id, question_types)
    token_available = payload.get("available_counts")
    if not isinstance(token_available, dict):
        raise _composition_error("PREVIEW_INVALID", "组卷预览库存快照缺失，请重新预览")
    try:
        normalized_token_available = {str(key): int(value) for key, value in token_available.items()}
    except (TypeError, ValueError) as exc:
        raise _composition_error("PREVIEW_INVALID", "组卷预览库存快照无效，请重新预览") from exc
    if normalized_token_available != current_available:
        raise _composition_error(
            "PREVIEW_INVENTORY_CHANGED",
            "题库库存已变化，请重新预览后再创建试卷",
            status_code=status.HTTP_409_CONFLICT,
            context={"available_counts": current_available},
        )

    resolved = list(zip(sections, counts))
    total = sum(count * section.score_per_question for section, count in resolved)
    if total != 100 or any(count < 1 for count in counts):
        raise _composition_error("PREVIEW_INVALID", "组卷预览分值无效，请重新预览")
    for section, count in resolved:
        if current_available.get(section.question_type, 0) < count:
            raise _composition_error(
                "PREVIEW_INVENTORY_CHANGED",
                "题库库存不足，请重新预览后再创建试卷",
                status_code=status.HTTP_409_CONFLICT,
                context={
                    "question_type": section.question_type,
                    "available": current_available.get(section.question_type, 0),
                    "required": count,
                },
            )
    return resolved


def _auto_compose_counts_fast(
    sections: list,
    available_counts: dict[str, int],
    *,
    with_metadata: bool = False,
) -> list[int] | tuple[list[int], int, bool]:
    """Efficient bounded composition search used by the public helper."""
    target = 100
    max_counts: list[int] = []
    for section in sections:
        available = available_counts.get(section.question_type, 0)
        max_count = min(available, target // section.score_per_question)
        if max_count < 1:
            raise _composition_error(
                "INSUFFICIENT_QUESTIONS",
                f"题库中没有可用的 '{section.question_type}' 题目",
                context={"question_type": section.question_type, "available": available, "required": 1},
            )
        max_counts.append(max_count)

    solution_counts: dict[int, int] = {0: 1}
    for section, max_count in zip(sections, max_counts):
        next_counts: dict[int, int] = {}
        for previous_total, ways in solution_counts.items():
            for count in range(1, max_count + 1):
                subtotal = previous_total + count * section.score_per_question
                if subtotal > target:
                    break
                next_counts[subtotal] = next_counts.get(subtotal, 0) + ways
        solution_counts = next_counts
    candidate_count = int(solution_counts.get(target, 0))
    if candidate_count == 0:
        configured = ", ".join(
            f"{section.question_type}={section.score_per_question}" for section in sections
        )
        raise _composition_error(
            "NO_EXACT_TOTAL",
            f"自动组卷无法按当前分值凑成100分（{configured}），请调整题型或每题分值",
            context={"target": target},
        )

    type_count = len(sections)
    min_remaining = [0] * (type_count + 1)
    max_remaining = [0] * (type_count + 1)
    for index in range(type_count - 1, -1, -1):
        min_remaining[index] = min_remaining[index + 1] + sections[index].score_per_question
        max_remaining[index] = max_remaining[index + 1] + max_counts[index] * sections[index].score_per_question

    # Very large score=1 inventories can have millions of compositions.  We
    # only need a representative, well-balanced sample in that case.
    enumeration_limit = 50_000 if candidate_count <= 50_000 else 5_000
    candidates: list[tuple[int, ...]] = []
    stopped = False
    ideal_score = target / type_count

    def visit(index: int, subtotal: int, vector: tuple[int, ...]) -> None:
        nonlocal stopped
        if stopped:
            return
        if index == type_count:
            if subtotal == target:
                candidates.append(vector)
                if len(candidates) >= enumeration_limit:
                    stopped = True
            return
        section = sections[index]
        score = section.score_per_question
        low = max(1, (target - subtotal - max_remaining[index + 1] + score - 1) // score)
        high = min(max_counts[index], (target - subtotal - min_remaining[index + 1]) // score)
        if low > high:
            return
        ordered = sorted(range(low, high + 1), key=lambda count: abs(count * score - ideal_score))
        for count in ordered:
            visit(index + 1, subtotal + count * score, vector + (count,))
            if stopped:
                return

    visit(0, 0, ())

    def score_loss(vector: tuple[int, ...]) -> float:
        ideal_share = 1 / type_count
        return sum(
            (count * section.score_per_question / target - ideal_share) ** 2
            for section, count in zip(sections, vector)
        )

    if type_count >= 3:
        candidates = [
            vector for vector in candidates
            if max(count * section.score_per_question / target for section, count in zip(sections, vector)) <= 0.60
        ]
        if not candidates:
            raise _composition_error(
                "COMPOSITION_IMBALANCED",
                "当前库存和分值只能生成超过60%单一题型的试卷",
                context={"max_share": 0.60},
            )
    candidates.sort(key=score_loss)
    selected = list(secrets.choice(candidates[: min(20, len(candidates))]))
    if with_metadata:
        return selected, candidate_count, candidate_count > 1
    return selected


def _auto_compose_counts(
    sections: list,
    available_counts: dict[str, int],
    *,
    with_metadata: bool = False,
) -> list[int] | tuple[list[int], int, bool]:
    """Find a balanced, random per-type composition totalling exactly 100."""

    return _auto_compose_counts_fast(sections, available_counts, with_metadata=with_metadata)


def _resolve_exam_sections(
    db: Session,
    bank_id: int | None,
    sections: list,
    auto_compose: bool,
) -> list[tuple[object, int]]:
    """Validate and resolve a complete exam composition configuration.

    Creation and editing must use the same rules.  In particular, automatic
    composition stores the calculated counts in ``exam_sections`` so later
    sessions use the exact configuration that was accepted by the server.
    """
    section_types = [section.question_type for section in sections]
    if len(section_types) != len(set(section_types)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Duplicate question_type in sections",
        )

    if not auto_compose and any(section.question_count is None for section in sections):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Manual composition requires question_count for every section",
        )

    if auto_compose:
        available_counts = _available_question_counts(db, bank_id, section_types)
        counts = _auto_compose_counts(sections, available_counts)
        resolved_sections = list(zip(sections, counts))
    else:
        resolved_sections = [
            (section, int(section.question_count))
            for section in sections
            if section.question_count is not None
        ]

    total = sum(count * section.score_per_question for section, count in resolved_sections)
    if total != 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Total score must be 100, got {total}",
        )

    for section, question_count in resolved_sections:
        query = db.query(Question).filter(Question.type == section.question_type)
        if bank_id is not None:
            query = query.filter(Question.bank_id == bank_id)
        available = query.count()
        if available < question_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Not enough '{section.question_type}' questions in bank "
                    f"(need {question_count}, have {available})"
                ),
            )

    return resolved_sections
