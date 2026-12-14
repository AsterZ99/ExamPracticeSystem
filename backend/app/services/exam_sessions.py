"""Exam-session finalization and background expiry maintenance.

The manual submit endpoint and the expiry worker intentionally share the same
finalization function. A session row is locked by the caller before entering
this function, so a retry or a concurrent worker observes the already-created
attempt instead of creating a second score.
"""

from __future__ import annotations

from datetime import datetime
import logging
import time
from typing import Any, Literal

from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.config import settings
from app.core.time import now_beijing
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.exam_session import ExamSession
from app.models.question_bank import QuestionBank
from app.models.user import User
from app.models.wrong import Wrong
from app.services.answers import (
    is_correct_answer,
    update_wrong_on_correct,
    update_wrong_on_incorrect,
)
from app.services.statistics_cache import invalidate_statistics_cache
from app.services.answer_facts import add_answer_facts, build_answer_facts

logger = logging.getLogger(__name__)


class ExamSessionFinalizationError(ValueError):
    """Raised when a session snapshot cannot be safely graded."""


def finalize_exam_session(
    db: Session,
    exam_session: ExamSession,
    *,
    exam: Exam,
    user: User,
    submitted_answers: dict[str, Any],
    reason: Literal["manual", "timeout"],
    now: datetime | None = None,
) -> Attempt:
    """Grade and persist one exam session inside the caller's transaction.

    ``exam_session`` must already be selected with ``FOR UPDATE``. The
    function flushes the attempt but does not commit; this keeps the session
    lifecycle, Wrong updates and Attempt insertion atomic. Calling it again
    for the same locked session is idempotent and returns the existing attempt.
    """

    existing = (
        db.query(Attempt)
        .filter(Attempt.session_id == exam_session.id)
        .order_by(Attempt.id.asc())
        .with_for_update()
        .first()
    )
    if existing is not None:
        # A historical row may have been created by an older deployment. Do
        # not mutate its immutable result; only make the lifecycle agree with
        # the fact that a finalized attempt exists.
        exam_session.status = "submitted"
        if exam_session.submitted_at is None:
            exam_session.submitted_at = existing.timestamp or now or now_beijing()
        exam_session.submission_reason = exam_session.submission_reason or reason
        return existing

    try:
        question_ids = [int(item) for item in (exam_session.question_ids or [])]
    except (TypeError, ValueError) as exc:
        raise ExamSessionFinalizationError("Exam session snapshot is invalid") from exc
    if not question_ids:
        raise ExamSessionFinalizationError("No questions in this exam session")
    if len(question_ids) != len(set(question_ids)):
        raise ExamSessionFinalizationError("Exam session contains duplicate question IDs")

    try:
        snapshot = list(exam_session.question_snapshot or [])
    except TypeError as exc:
        raise ExamSessionFinalizationError("Exam session snapshot is invalid") from exc
    if any(
        not isinstance(item, dict)
        or any(key not in item for key in ("id", "type", "answer"))
        for item in snapshot
    ):
        raise ExamSessionFinalizationError("Exam session snapshot is invalid")
    try:
        snapshot_map = {int(item["id"]): item for item in snapshot}
    except (KeyError, TypeError, ValueError) as exc:
        raise ExamSessionFinalizationError("Exam session snapshot is invalid") from exc
    if set(snapshot_map) != set(question_ids):
        raise ExamSessionFinalizationError("Exam session snapshot is invalid")

    expected_keys = {str(question_id) for question_id in question_ids}
    unknown_answers = set(submitted_answers) - expected_keys
    if unknown_answers:
        raise ExamSessionFinalizationError("Answers contain questions outside the exam session")

    current = now or now_beijing()
    details: list[dict[str, Any]] = []
    score = 0
    total_score = 0

    for question_id in question_ids:
        question = snapshot_map[question_id]
        question_type = str(question.get("type") or "")
        try:
            per_question_score = int(question.get("score") or 1)
        except (TypeError, ValueError) as exc:
            raise ExamSessionFinalizationError("Exam session snapshot is invalid") from exc
        if per_question_score <= 0:
            raise ExamSessionFinalizationError("Exam session snapshot is invalid")
        total_score += per_question_score
        raw_user_answer = submitted_answers.get(str(question_id), "")
        correct = is_correct_answer(raw_user_answer, question.get("answer", ""), question_type)

        # Empty answers are not attempts and therefore do not create or
        # advance a Wrong record. Multiple-choice answers must remain arrays
        # for grading; formatting is performed only when returning details.
        if raw_user_answer is None:
            display_answer = ""
        elif isinstance(raw_user_answer, list):
            display_answer = ", ".join(str(item) for item in raw_user_answer)
        else:
            display_answer = str(raw_user_answer).strip()
        has_answer = bool(display_answer)
        if question_type == "multiple":
            # New clients send arrays, while legacy clients may still send a
            # comma-separated string. Both are valid answer payloads; only
            # an empty collection/string is treated as unanswered.
            has_answer = (
                isinstance(raw_user_answer, (list, tuple)) and bool(raw_user_answer)
            ) or (
                isinstance(raw_user_answer, str) and bool(raw_user_answer.strip())
            )

        if has_answer:
            wrong_record = (
                db.query(Wrong)
                .filter(Wrong.user_id == user.id, Wrong.question_id == question_id)
                .with_for_update()
                .first()
            )
            if correct:
                score += per_question_score
                update_wrong_on_correct(user.id, question_id, wrong_record, db)
            else:
                update_wrong_on_incorrect(user.id, question_id, wrong_record, db)

        details.append({
            **question,
            "user_answer": raw_user_answer,
            "correct": correct,
        })

    # Store exactly the object that was graded. In particular, a manual submit
    # is the server draft merged with the request body, while timeout
    # finalization receives only the last server-owned draft.
    finalized_answers = dict(submitted_answers)
    exam_session.draft_answers = finalized_answers
    exam_session.submitted_at = current
    exam_session.status = "submitted"
    exam_session.submission_reason = reason

    exam_bank_id = getattr(exam, "bank_id", None)
    bank_name = (
        db.query(QuestionBank.name)
        .filter(QuestionBank.id == exam_bank_id)
        .scalar()
        if exam_bank_id is not None
        else None
    )
    attempt = Attempt(
        user_id=user.id,
        user_id_snapshot=user.id,
        username_snapshot=user.username,
        exam_id=exam.id,
        exam_name_snapshot=exam.name,
        bank_id_snapshot=exam_bank_id,
        bank_name_snapshot=bank_name,
        answers=finalized_answers,
        score=score,
        total_score=total_score,
        question_ids=question_ids,
        question_snapshot=details,
        session_id=exam_session.id,
    )
    db.add(attempt)
    db.flush()
    if settings.STATISTICS_FACT_WRITES:
        add_answer_facts(
            db,
            build_answer_facts(
                source_type="exam",
                source_id=attempt.id,
                items=details,
                answered_at=current,
                user_id=user.id,
                username=user.username,
                exam_id=exam.id,
                exam_name=exam.name,
                # Q148/B1：在线写入也要带事件级题库，与 backfill 的回退顺序一致，
                # 否则题目快照缺 bank_id 时两套构建结果不同。
                bank_id=exam_bank_id,
                bank_name=bank_name,
            ),
        )
    return attempt


def expire_active_sessions_once(now: datetime | None = None) -> int:
    """Finalize due sessions one at a time with an independent row lock.

    The previous implementation selected every due row in one transaction,
    then committed inside the loop.  After the first commit the remaining ORM
    objects no longer had a lock, allowing a second worker to race them and a
    single database error to abort the whole sweep.  This loop claims exactly
    one row using ``FOR UPDATE SKIP LOCKED`` and grades it before committing;
    every next iteration re-queries and re-locks its row.  A failed row is
    recorded and skipped for this sweep so later sessions can still finish;
    the next maintenance tick retries transient failures.
    """

    current = now or now_beijing()
    finalized = 0
    claimed = 0
    expired = 0
    failed = 0
    max_latency = 0.0
    failed_ids: set[int] = set()
    finished_user_ids: set[int] = set()
    started = time.monotonic()

    while True:
        db = SessionLocal()
        session_id: int | None = None
        try:
            query = db.query(ExamSession).filter(
                and_(
                    ExamSession.status == "active",
                    ExamSession.expires_at <= current,
                )
            )
            if failed_ids:
                query = query.filter(~ExamSession.id.in_(failed_ids))
            session = (
                query.order_by(ExamSession.id.asc())
                .with_for_update(skip_locked=True)
                .first()
            )
            # A few lightweight unit-test doubles return ``[row]`` from
            # ``first()``; normal SQLAlchemy sessions always return the row.
            if isinstance(session, list):
                session = session[0] if session else None
            if session is None:
                db.rollback()
                break
            session_id = int(session.id)
            claimed += 1
            claim_started = time.monotonic()
            exam = db.query(Exam).filter(Exam.id == session.exam_id).first()
            user = db.query(User).filter(User.id == session.user_id).first()
            if exam is None or user is None:
                raise ExamSessionFinalizationError("Exam session owner or exam no longer exists")
            finalize_exam_session(
                db,
                session,
                exam=exam,
                user=user,
                submitted_answers=dict(session.draft_answers or {}),
                reason="timeout",
                now=current,
            )
            db.commit()
            finalized += 1
            finished_user_ids.add(int(session.user_id))
            max_latency = max(max_latency, time.monotonic() - claim_started)
        except ExamSessionFinalizationError:
            db.rollback()
            # Keep an unsafe legacy row distinguishable from a graded
            # timeout. The worker will not retry it forever.
            if session_id is not None:
                stale_db = SessionLocal()
                try:
                    try:
                        stale = (
                            stale_db.query(ExamSession)
                            .filter(ExamSession.id == session_id)
                            .with_for_update()
                            .first()
                        )
                        if stale is not None and stale.status == "active":
                            stale.status = "expired"
                            stale.submission_reason = None
                            stale_db.commit()
                            expired += 1
                        else:
                            stale_db.rollback()
                    except Exception:
                        stale_db.rollback()
                        failed_ids.add(session_id)
                        failed += 1
                        logger.exception("failed to quarantine malformed exam session; will retry next sweep", extra={"session_id": session_id})
                finally:
                    stale_db.close()
        except Exception:
            db.rollback()
            if session_id is not None:
                failed_ids.add(session_id)
                failed += 1
                logger.exception("exam expiry finalization failed; will retry next sweep", extra={"session_id": session_id})
            else:
                # A failure while claiming the next row (for example a
                # temporarily unavailable database) has no safe session ID
                # to quarantine.  End this sweep and let the next scheduled
                # tick retry instead of spinning forever.
                logger.exception("exam expiry claim failed; ending sweep for retry")
                break
        finally:
            db.close()

    if finalized:
        # WP-1：只让被结算用户的看板失效，保留其他用户缓存（此前每 30s 全清一次）。
        # 不变式：finished_user_ids 与 finalized 同步递增，实际不会为空；若将来重构
        # 导致不同步，空集会让全局面板静默过期，这里显式补全局前缀作防御。
        if finished_user_ids:
            invalidate_statistics_cache(user_ids=finished_user_ids)
        else:
            invalidate_statistics_cache(prefixes=("analysis", "pk/rankings", "exams/rankings"))
    backlog: int | None = None
    probe_db = SessionLocal()
    try:
        backlog = probe_db.query(ExamSession.id).filter(
            ExamSession.status == "active",
            ExamSession.expires_at <= current,
        ).count()
    except Exception:
        probe_db.rollback()
        logger.exception("exam expiry backlog probe failed")
    finally:
        probe_db.close()
    logger.info(
        "exam expiry sweep claimed=%d finalized=%d quarantined=%d failed=%d "
        "skipped=%d backlog=%s max_latency_ms=%.1f duration_ms=%.1f",
        claimed,
        finalized,
        expired,
        failed,
        len(failed_ids),
        backlog,
        max_latency * 1000,
        (time.monotonic() - started) * 1000,
    )
    return finalized
