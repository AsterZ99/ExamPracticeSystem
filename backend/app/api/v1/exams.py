import csv
import io
import random
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.exc import IntegrityError

from app.core.database import get_db
from app.core.security import require_password_ready, get_ready_user_id
from app.core.config import settings
from app.core.time import now_beijing
from app.models.exam import Exam
from app.models.exam_section import ExamSection
from app.models.question import Question
from app.models.attempt import Attempt
from app.models.exam_session import ExamSession
from app.services.exam_sessions import finalize_exam_session, ExamSessionFinalizationError
from app.schemas.exam import (
    ExamCreate,
    ExamOut,
    ExamUpdate,
    ExamSessionOut,
    ExamSessionDraft,
    ExamSessionDraftOut,
    VisibilityUpdate,
    ExamComposePreviewRequest,
    ExamComposePreviewOut,
    ExamComposePreviewSection,
)
from app.schemas.question import ExamQuestionOut, QuestionOut
from app.schemas.attempt import AttemptSubmit, AttemptOut, AttemptResult
from app.models.user import User
from app.services.history import historical_answered_items
from app.services.statistics_cache import invalidate_statistics_cache, statistics_cache
from app.services.exam_composition import (
    _auto_compose_counts,
    _available_question_counts,
    _composition_error,
    _create_composition_token,
    _resolve_composition_token,
    _resolve_exam_sections,
)
from app.services.exam_content import (
    _select_exam_questions,
    _session_out,
    _session_question_ids,
    _snapshot_question,
)
from app.services.exam_results import (
    _attempt_display_name,
    _attempt_display_names,
    _attempt_result_from_record,
    _compute_exam_rankings,
    _ensure_exam_visible,
)

router = APIRouter(prefix="/exams", tags=["exams"])


def _exam_to_out(exam: Exam) -> ExamOut:
    return ExamOut(
        id=exam.id,
        name=exam.name,
        duration_minutes=exam.duration_minutes,
        creator_id=exam.creator_id,
        creator_name=exam.creator.username if exam.creator else None,
        visibility=exam.visibility,
        shuffle_options=exam.shuffle_options,
        auto_compose=exam.auto_compose,
        create_time=exam.create_time,
        bank_id=exam.bank_id,
        sections=exam.sections if hasattr(exam, "sections") and exam.sections else [],
    )


def _question_out(q: Question, score: int, shuffle_options: bool = False) -> ExamQuestionOut:
    out = ExamQuestionOut.model_validate({**QuestionOut.model_validate(q).model_dump(), "score": score})
    if shuffle_options and q.type in ("single", "multiple") and q.options and len(q.options) > 2:
        shuffled = list(q.options)
        random.shuffle(shuffled)
        out.options = shuffled
    return out


@router.get("", response_model=list[ExamOut])
def list_exams(
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    q = db.query(Exam).options(selectinload(Exam.sections))
    if not user or user.role != "admin":
        q = q.filter(
            (Exam.visibility.in_(["official", "shared"]))
            | (Exam.creator_id == user_id)
        )
    exams = q.order_by(Exam.create_time.desc()).all()
    return [_exam_to_out(e) for e in exams]


@router.post("/compose-preview", response_model=ExamComposePreviewOut)
def compose_preview(
    body: ExamComposePreviewRequest,
    current_user: User = Depends(require_password_ready),
    db: Session = Depends(get_db),
):
    """Calculate and sign an automatic-paper composition without persisting it."""
    if any(section.question_count is not None for section in body.sections):
        raise _composition_error("INVALID_COMPOSITION", "自动组卷预览不能直接指定题数")
    section_types = [section.question_type for section in body.sections]
    if len(section_types) != len(set(section_types)):
        raise _composition_error("INVALID_COMPOSITION", "题型不能重复")
    available_counts = _available_question_counts(db, body.bank_id, section_types)
    counts, candidate_count, randomized = _auto_compose_counts(
        body.sections,
        available_counts,
        with_metadata=True,
    )
    resolved_sections = [
        ExamComposePreviewSection(
            question_type=section.question_type,
            question_count=count,
            score_per_question=section.score_per_question,
            subtotal_score=count * section.score_per_question,
            available_count=available_counts.get(section.question_type, 0),
        )
        for section, count in zip(body.sections, counts)
    ]
    warnings = []
    if not randomized:
        warnings.append("当前配置只有一种可行分布")
    return ExamComposePreviewOut(
        resolved_sections=resolved_sections,
        subtotal_score=sum(item.subtotal_score for item in resolved_sections),
        total_questions=sum(item.question_count for item in resolved_sections),
        available_counts=available_counts,
        candidate_count=candidate_count,
        randomized=randomized,
        warnings=warnings,
        composition_token=_create_composition_token(
            current_user,
            body.bank_id,
            body.sections,
            counts,
            available_counts,
        ),
    )


@router.post("", response_model=ExamOut, status_code=status.HTTP_201_CREATED)
def create_exam(
    body: ExamCreate,
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()

    visibility = body.visibility
    if visibility == "official" and (not user or user.role != "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only admin can create official exams")

    if body.auto_compose:
        if any(section.question_count is not None for section in body.sections):
            raise _composition_error("INVALID_COMPOSITION", "自动组卷不能直接指定题数")
        if not settings.AUTO_COMPOSE_PREVIEW_REQUIRED:
            resolved_sections = _resolve_exam_sections(db, body.bank_id, body.sections, True)
        elif not body.composition_token:
            # Preserve actionable validation for mathematically impossible
            # configurations while still requiring a signed preview for any
            # successful automatic-paper creation.
            _resolve_exam_sections(db, body.bank_id, body.sections, True)
            raise _composition_error("PREVIEW_REQUIRED", "请先预览并确认自动组卷分布")
        else:
            resolved_sections = _resolve_composition_token(
                body.composition_token,
                user=user,
                bank_id=body.bank_id,
                sections=body.sections,
                db=db,
            )
    else:
        if body.composition_token is not None:
            raise _composition_error("INVALID_COMPOSITION", "手动组卷不能提交自动预览凭证")
        resolved_sections = _resolve_exam_sections(db, body.bank_id, body.sections, False)

    exam = Exam(
        name=body.name,
        duration_minutes=body.duration_minutes,
        creator_id=user_id,
        visibility=visibility,
        bank_id=body.bank_id,
        shuffle_options=body.shuffle_options,
        auto_compose=body.auto_compose,
    )
    db.add(exam)
    db.flush()

    for s, question_count in resolved_sections:
        db.add(ExamSection(
            exam_id=exam.id,
            question_type=s.question_type,
            question_count=question_count,
            score_per_question=s.score_per_question,
        ))
    db.commit()
    db.refresh(exam)
    return _exam_to_out(exam)


@router.get("/{exam_id}", response_model=ExamOut)
def get_exam(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_password_ready)):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)
    return _exam_to_out(exam)


@router.get("/{exam_id}/questions", response_model=list[ExamQuestionOut])
def get_exam_questions(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_password_ready)):
    """Return legacy exam questions without leaking answer keys or explanations."""
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)

    entries = _select_exam_questions(exam, db)
    questions = [_question_out(question, score, exam.shuffle_options) for question, score in entries]
    for question in questions:
        question.answer = ""
        question.explanation = None
    return questions


@router.post("/{exam_id}/start", response_model=ExamSessionOut, status_code=status.HTTP_201_CREATED)
def start_exam(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
):
    """Create or resume the single active session for this user and exam."""
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)

    now = now_beijing()
    active = (
        db.query(ExamSession)
        .filter(
            ExamSession.user_id == current_user.id,
            ExamSession.exam_id == exam.id,
            ExamSession.status == "active",
        )
        .with_for_update()
        .first()
    )
    if active is not None:
        expires_at = active.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=now.tzinfo)
        if now < expires_at:
            return _session_out(active, reused=True)
        # Do not discard the last server-owned draft when a new attempt is
        # started after the deadline. Finalize the old paper first; only an
        # unsafe legacy snapshot is left as ``expired`` without a score.
        try:
            finalize_exam_session(
                db,
                active,
                exam=exam,
                user=current_user,
                submitted_answers=dict(active.draft_answers or {}),
                reason="timeout",
                now=now,
            )
            db.commit()
            invalidate_statistics_cache(user_id=current_user.id)
        except ExamSessionFinalizationError:
            db.rollback()
            stale = db.query(ExamSession).filter(ExamSession.id == active.id).with_for_update().first()
            if stale is not None and stale.status == "active":
                stale.status = "expired"
                stale.submission_reason = None
                db.commit()

    entries = _select_exam_questions(exam, db)
    if not entries:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No questions in this exam")

    started_at = now
    expires_at = started_at + timedelta(minutes=exam.duration_minutes or 30)
    snapshot = [_snapshot_question(question, score, exam.shuffle_options) for question, score in entries]
    question_ids = [item["id"] for item in snapshot]
    session = ExamSession(
        user_id=current_user.id,
        exam_id=exam.id,
        question_ids=question_ids,
        question_snapshot=snapshot,
        started_at=started_at,
        expires_at=expires_at,
        status="active",
        draft_answers={},
        marked_question_ids=[],
    )
    db.add(session)
    try:
        db.commit()
    except IntegrityError:
        # Concurrent start requests race on the partial unique index.  Return
        # the winner's immutable session instead of creating a second paper.
        db.rollback()
        existing = (
            db.query(ExamSession)
            .filter(
                ExamSession.user_id == current_user.id,
                ExamSession.exam_id == exam.id,
                ExamSession.status == "active",
            )
            .first()
        )
        if existing is None:
            raise
        return _session_out(existing, reused=True)
    db.refresh(session)
    return _session_out(session)


@router.put("/{exam_id}/sessions/{session_id}/draft", response_model=ExamSessionDraftOut)
def save_exam_draft(
    exam_id: int,
    session_id: int,
    body: ExamSessionDraft,
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    """Persist the latest answers and marked-question state for a session."""
    session = (
        db.query(ExamSession)
        .filter(
            ExamSession.id == session_id,
            ExamSession.exam_id == exam_id,
            ExamSession.user_id == user_id,
        )
        .with_for_update()
        .first()
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found")
    if session.status != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "SESSION_NOT_ACTIVE",
                "message": "Exam session is no longer active",
                "context": {"revision": int(session.revision or 0), "status": session.status},
            },
        )

    now = now_beijing()
    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=now.tzinfo)
    if now >= expires_at:
        exam = db.query(Exam).filter(Exam.id == exam_id).first()
        user = db.query(User).filter(User.id == user_id).first()
        try:
            if exam is None or user is None:
                raise ExamSessionFinalizationError("Exam session owner or exam no longer exists")
            finalize_exam_session(
                db,
                session,
                exam=exam,
                user=user,
                submitted_answers=dict(session.draft_answers or {}),
                reason="timeout",
                now=now,
            )
            db.commit()
            invalidate_statistics_cache(user_id=user.id)
        except ExamSessionFinalizationError:
            db.rollback()
            stale = db.query(ExamSession).filter(ExamSession.id == session.id).with_for_update().first()
            if stale is not None and stale.status == "active":
                stale.status = "expired"
                stale.submission_reason = None
                db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "SESSION_EXPIRED",
                "message": "Exam session has expired",
                "context": {"revision": int(session.revision or 0)},
            },
        )

    current_revision = int(session.revision or 0)
    if body.expected_revision != current_revision:
        # The row is locked above, so the payload below is a coherent server
        # snapshot.  Crucially, no draft fields are changed on this branch.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DRAFT_CONFLICT",
                "message": "Exam draft revision is stale",
                "context": {
                    "server_revision": current_revision,
                    "server_answers": dict(session.draft_answers or {}),
                    "server_marked_question_ids": [int(item) for item in (session.marked_question_ids or [])],
                },
            },
        )

    valid_ids = _session_question_ids(session)
    try:
        incoming_ids = {int(key) for key in body.answers}
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Answer question IDs must be integers") from exc
    if not incoming_ids.issubset(valid_ids):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Answers contain questions outside the exam session")
    marked = [int(question_id) for question_id in body.marked_question_ids]
    if len(marked) != len(set(marked)):
        marked = list(dict.fromkeys(marked))
    if not set(marked).issubset(valid_ids):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Marked questions contain IDs outside the exam session")

    # Draft requests carry the complete client snapshot.  Replacing instead
    # of merging lets a client explicitly clear an answer that was removed in
    # an offline edit and keeps the revision contract deterministic.
    draft = dict(body.answers)
    session.draft_answers = draft
    session.marked_question_ids = marked
    session.draft_updated_at = now
    session.revision = current_revision + 1
    db.commit()
    return ExamSessionDraftOut(
        session_id=session.id,
        exam_id=session.exam_id,
        status=session.status,
        revision=int(session.revision or 0),
        draft_answers=draft,
        marked_question_ids=marked,
        draft_updated_at=session.draft_updated_at,
    )


@router.post("/{exam_id}/submit", response_model=AttemptResult)
def submit_exam(
    exam_id: int,
    body: AttemptSubmit,
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    current_user = db.query(User).filter(User.id == user_id).first()
    if not current_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    _ensure_exam_visible(exam, current_user)

    if body.session_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="session_id is required")

    exam_session = (
        db.query(ExamSession)
        .filter(ExamSession.id == body.session_id)
        .with_for_update()
        .first()
    )
    if not exam_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found")
    if exam_session.user_id != user_id or exam_session.exam_id != exam_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to submit this exam session")
    if exam_session.status == "submitted" or exam_session.submitted_at is not None:
        existing_attempt = (
            db.query(Attempt)
            .filter(Attempt.session_id == exam_session.id)
            .order_by(Attempt.id.desc())
            .first()
        )
        if existing_attempt is not None:
            return _attempt_result_from_record(existing_attempt)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam session has already been submitted")

    current_revision = int(exam_session.revision or 0)
    if body.expected_revision != current_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DRAFT_CONFLICT",
                "message": "Exam draft revision is stale",
                "context": {
                    "server_revision": current_revision,
                    "server_answers": dict(exam_session.draft_answers or {}),
                    "server_marked_question_ids": [int(item) for item in (exam_session.marked_question_ids or [])],
                },
            },
        )

    question_ids = [int(question_id) for question_id in (exam_session.question_ids or [])]
    if body.question_ids != question_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Submitted question IDs do not match the exam session")

    stored_answers = dict(exam_session.draft_answers or {})
    # Once the deadline has passed, only the last server-owned draft is valid;
    # a late request cannot smuggle in answers that were never persisted.
    now = now_beijing()
    expires_at = exam_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=now.tzinfo)
    timed_out = now >= expires_at
    submitted_answers = stored_answers if timed_out else {**stored_answers, **body.answers}

    try:
        attempt = finalize_exam_session(
            db,
            exam_session,
            exam=exam,
            user=current_user,
            submitted_answers=submitted_answers,
            reason="timeout" if timed_out else "manual",
            now=now,
        )
    except ExamSessionFinalizationError as exc:
        db.rollback()
        message = str(exc)
        code = status.HTTP_500_INTERNAL_SERVER_ERROR if "snapshot" in message else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=message) from exc

    db.commit()
    db.refresh(attempt)
    invalidate_statistics_cache(user_id=current_user.id)
    return _attempt_result_from_record(attempt)


@router.get("/{exam_id}/results", response_model=list[AttemptOut])
def get_results(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_password_ready)):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)
    q_filter = [Attempt.exam_id == exam_id]
    if current_user.role != "admin":
        q_filter.append(Attempt.user_id == current_user.id)
    return db.query(Attempt).filter(*q_filter).order_by(Attempt.timestamp.desc()).all()


@router.get("/{exam_id}/rankings")
def get_rankings(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_password_ready)):
    # Authorisation must run for every request, even when the ranking result
    # itself is served from a shared cache entry.
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)
    return statistics_cache.get_or_compute(
        ("exams/rankings", exam_id),
        lambda: _compute_exam_rankings(exam_id, db, current_user),
    )


@router.patch("/{exam_id}/visibility", response_model=ExamOut)
def update_visibility(
    exam_id: int,
    body: VisibilityUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")

    if body.visibility == "official" and current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only admin can set visibility to official")

    if current_user.role != "admin" and exam.creator_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to change visibility of this exam")

    exam.visibility = body.visibility
    db.commit()
    db.refresh(exam)
    return _exam_to_out(exam)


@router.put("/{exam_id}", response_model=ExamOut)
def update_exam(
    exam_id: int,
    body: ExamUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    if current_user.role != "admin" and exam.creator_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to edit this exam")
    if body.sections is not None:
        if exam.question_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="固定题目试卷不支持编辑组卷配置，请重新创建试卷",
            )
        auto_compose = exam.auto_compose if body.auto_compose is None else body.auto_compose
        if auto_compose:
            if any(section.question_count is not None for section in body.sections):
                raise _composition_error("INVALID_COMPOSITION", "自动组卷不能直接指定题数")
            if not settings.AUTO_COMPOSE_PREVIEW_REQUIRED:
                resolved_sections = _resolve_exam_sections(db, exam.bank_id, body.sections, True)
            elif not body.composition_token:
                _resolve_exam_sections(db, exam.bank_id, body.sections, True)
                raise _composition_error("PREVIEW_REQUIRED", "请先预览并确认自动组卷分布")
            else:
                resolved_sections = _resolve_composition_token(
                    body.composition_token,
                    user=current_user,
                    bank_id=exam.bank_id,
                    sections=body.sections,
                    db=db,
                )
        else:
            if body.composition_token is not None:
                raise _composition_error("INVALID_COMPOSITION", "手动组卷不能提交自动预览凭证")
            resolved_sections = _resolve_exam_sections(db, exam.bank_id, body.sections, False)
        db.query(ExamSection).filter(ExamSection.exam_id == exam.id).delete(
            synchronize_session=False,
        )
        for section, question_count in resolved_sections:
            db.add(ExamSection(
                exam_id=exam.id,
                question_type=section.question_type,
                question_count=question_count,
                score_per_question=section.score_per_question,
            ))
        exam.auto_compose = auto_compose
    elif body.auto_compose is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="修改组卷方式时必须同时提交完整 sections 配置",
        )
    elif body.composition_token is not None:
        raise _composition_error("INVALID_COMPOSITION", "提交自动预览凭证时必须同时提交 sections")
    if body.name is not None:
        exam.name = body.name
    if body.duration_minutes is not None:
        exam.duration_minutes = body.duration_minutes
    if body.shuffle_options is not None:
        exam.shuffle_options = body.shuffle_options
    db.commit()
    updated_exam = (
        db.query(Exam)
        .options(selectinload(Exam.sections))
        .filter(Exam.id == exam.id)
        .first()
    )
    return _exam_to_out(updated_exam or exam)


@router.delete("/{exam_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_exam(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_password_ready),
):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    if current_user.role != "admin" and exam.creator_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to delete this exam")
    from app.models.exam_section import ExamSection
    db.query(ExamSection).filter(ExamSection.exam_id == exam_id).delete()
    # Attempts are historical evidence.  The SET NULL FK detaches the live
    # exam while preserving the score and exam_name_snapshot.
    db.delete(exam)
    db.commit()


@router.get("/{exam_id}/export")
def export_exam_results(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_password_ready)):
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only admin can export results")
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")

    attempts = db.query(Attempt).filter(Attempt.exam_id == exam_id).order_by(Attempt.timestamp.asc()).all()
    if not attempts:
        output = io.StringIO()
        output.write("\uFEFF")
        output.write("暂无提交记录\n")
        return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=exam_{exam_id}_results.csv"})

    names = _attempt_display_names(db, attempts)

    def user_key(attempt: Attempt):
        return attempt.user_id_snapshot or attempt.user_id or attempt.username_snapshot or f"deleted-{attempt.id}"

    scores_by_user: dict[object, list[int]] = {}
    accuracy_by_user: dict[object, dict] = {}
    for a in attempts:
        key = user_key(a)
        scores_by_user.setdefault(key, []).append(a.score or 0)
        accuracy_by_user.setdefault(key, {"correct": 0, "total": 0})
        for _, item, _, correct in historical_answered_items(a):
            accuracy_by_user[key]["total"] += 1
            if correct:
                accuracy_by_user[key]["correct"] += 1

    all_scores = [a.score for a in attempts]
    exam_avg = round(sum(all_scores) / len(all_scores), 1)

    output = io.StringIO()
    output.write("\uFEFF")
    writer = csv.writer(output)
    writer.writerow(["试卷平均分", exam_avg])
    writer.writerow([])
    writer.writerow(["用户名", "总分", "平均分", "正确率"])

    for a in attempts:
        username = _attempt_display_name(names, a)
        key = user_key(a)
        user_scores = scores_by_user.get(key, [])
        user_avg = round(sum(user_scores) / len(user_scores), 1) if user_scores else 0.0
        acc = accuracy_by_user.get(key)
        rate = f"{round(acc['correct'] / acc['total'] * 100, 1)}%" if acc and acc["total"] else "0%"
        writer.writerow([username, a.score, user_avg, rate])

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=exam_{exam_id}_results.csv"},
    )
