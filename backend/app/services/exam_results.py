"""成绩结果重放、展示名与考场排行榜（从 `api.v1.exams` 拆出）。

`_attempt_result_from_record` 的幂等提交响应重放、`_attempt_display_names`
的共享展示名口径以及 `_compute_exam_rankings` 的最佳成绩排名，都是独立的
业务规则，与路由层分离后可在服务层单测。
"""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.user import User
from app.schemas.attempt import AttemptResult, QuestionResult
from app.services.display_names import UserNames


def _attempt_result_from_record(attempt: Attempt) -> AttemptResult:
    """Rehydrate an idempotent submit response from the immutable snapshot."""
    details: list[QuestionResult] = []
    for item in list(attempt.question_snapshot or []):
        raw_answer = item.get("user_answer", "")
        if isinstance(raw_answer, list):
            display_answer = ", ".join(str(value) for value in raw_answer)
        else:
            display_answer = str(raw_answer or "").strip()
        max_score = int(item.get("score") or 1)
        correct = bool(item.get("correct"))
        details.append(
            QuestionResult(
                question_id=int(item["id"]),
                correct=correct,
                user_answer=display_answer,
                correct_answer=str(item.get("answer") or ""),
                score=max_score if correct else 0,
                max_score=max_score,
                explanation=item.get("explanation"),
                explanation_origin=item.get("explanation_origin"),
            )
        )
    return AttemptResult(
        attempt_id=attempt.id,
        score=int(attempt.score or 0),
        total=int(attempt.total_score if attempt.total_score is not None else sum(item.max_score for item in details)),
        details=details,
    )


def _ensure_exam_visible(exam: Exam, user: User) -> None:
    if user.role == "admin":
        return
    if exam.visibility in ("official", "shared") or exam.creator_id == user.id:
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to access this exam")


def _attempt_display_names(db: Session, attempts: list[Attempt]) -> UserNames:
    """Resolve attempt user names through the shared display-name rule.

    AUD6-05: the exam ranking and the CSV export both used to prefer the
    immutable ``username_snapshot``, so a renamed user appeared with their old
    name here while the admin dashboard already showed the current one.  The
    fallback is also ``USER_FALLBACK`` instead of a ``用户#N`` guess, matching
    the rule used by every other statistical row.
    """

    names = UserNames()
    observed: set[int] = set()
    for attempt in attempts:
        names.observe_row(
            user_id_snapshot=attempt.user_id_snapshot,
            user_id=attempt.user_id,
            username_snapshot=attempt.username_snapshot,
            event_at=attempt.timestamp,
            row_id=attempt.id,
        )
        resolved = attempt.user_id_snapshot or attempt.user_id
        if resolved is not None:
            observed.add(int(resolved))
    if observed:
        # Only the ids the attempts actually reference, so the live lookup stays
        # bounded by the attempt set rather than the whole user table.
        names.add_live_rows(
            db.query(User.id, User.username).filter(User.id.in_(observed)).all()
        )
    return names


def _attempt_display_name(names: UserNames, attempt: Attempt) -> str:
    return names.name(names.key(attempt.user_id_snapshot, attempt.user_id, attempt.username_snapshot))


def _compute_exam_rankings(exam_id: int, db: Session, current_user: User) -> list[dict[str, object]]:
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)
    attempts = db.query(Attempt).filter(Attempt.exam_id == exam_id).order_by(Attempt.timestamp.asc(), Attempt.id.asc()).all()
    names = _attempt_display_names(db, attempts)
    best: dict[object, Attempt] = {}
    for attempt in attempts:
        key: object = attempt.user_id_snapshot or attempt.user_id or attempt.username_snapshot
        previous = best.get(key)
        if previous is None or (attempt.score, -(attempt.timestamp.timestamp() if attempt.timestamp else 0)) > (
            previous.score, -(previous.timestamp.timestamp() if previous.timestamp else 0)
        ):
            best[key] = attempt
    ranked = sorted(
        best.values(),
        key=lambda attempt: (
            -(attempt.score or 0),
            attempt.timestamp is None,
            attempt.timestamp,
            attempt.user_id_snapshot or attempt.user_id or 0,
        ),
    )
    return [
        {
            "rank": i + 1,
            "user_id": attempt.user_id_snapshot or attempt.user_id,
            "username": _attempt_display_name(names, attempt),
            "score": attempt.score,
            "time": attempt.timestamp.isoformat() if attempt.timestamp else None,
        }
        for i, attempt in enumerate(ranked)
    ]
