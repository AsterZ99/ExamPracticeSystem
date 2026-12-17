from datetime import timedelta
import random
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import false, func, or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_ready_user_id
from app.core.time import now_beijing
from app.models.practice_session import PracticeSession
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.schemas.practice_session import (
    PracticeAnswerCreate,
    PracticeAnswerResult,
    PracticeSessionCreate,
    PracticeSessionItem,
    PracticeSessionItems,
    PracticeSessionSummary,
)
from app.services.postgres_locks import (
    PRACTICE_SESSION_LOCK_NAMESPACE,
    acquire_advisory_xact_lock,
)
from app.services.question_import import VALID_TYPES, _matches_answer_filters
from app.services.answers import JUDGE_FALSE_VALUES, JUDGE_TRUE_VALUES, normalize_judge

def _normalized_answer_expr(column):
    """判断题答案的 SQL 归一化：去掉 \r\n 再 trim 首尾空格。

    与 Python 侧 ``normalize_judge`` 的 ``strip()`` 对称（``trim`` 只去空格，
    所以先 ``replace`` 掉换行符）；SQLite 与 PostgreSQL 都支持这两个函数。
    """

    return func.trim(func.replace(func.replace(column, "\r", ""), "\n", ""))


router = APIRouter(prefix="/practice-sessions", tags=["practice-sessions"])


def _normalise_types(value: list[str] | str) -> list[str]:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return [str(item).strip() for item in value if str(item).strip()]


def _session_or_404(
    session_id: int,
    user_id: int,
    db: Session,
    *,
    lock: bool = False,
) -> PracticeSession:
    query = db.query(PracticeSession).filter(
        PracticeSession.id == session_id,
        PracticeSession.user_id == user_id,
    )
    if lock:
        query = query.with_for_update()
    session = query.first()
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Practice session not found")
    now = now_beijing()
    if session.status == "active" and session.expires_at <= now:
        session.status = "expired"
        db.commit()
    if session.status != "active":
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Practice session has expired or closed")
    session.last_access_at = now
    return session


def _summary(session: PracticeSession) -> PracticeSessionSummary:
    total = int(session.total_count or 0)
    page_size = int(session.config.get("page_size", settings.PRACTICE_SESSION_PAGE_SIZE)) if isinstance(session.config, dict) else settings.PRACTICE_SESSION_PAGE_SIZE
    answer_map = session.answers if isinstance(session.answers, dict) else {}
    return PracticeSessionSummary(
        practice_session_id=session.id,
        mode=session.mode,
        total=total,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size if total else 0,
        question_ids=[int(item) for item in (session.question_ids or [])],
        question_types=[str(item) for item in (session.question_types or [])],
        answered_question_ids=[int(question_id) for question_id, state in answer_map.items() if isinstance(state, dict) and "correct" in state],
        correct_question_ids=[int(question_id) for question_id, state in answer_map.items() if isinstance(state, dict) and state.get("correct") is True],
        expires_at=session.expires_at,
        status=session.status,
    )


def _ordered_options(question: Question, session: PracticeSession) -> list[str] | None:
    if not question.options:
        return None
    options = list(question.options)
    if session.config.get("shuffle_options") and question.type in ("single", "multiple") and len(options) > 2:
        random.Random(int(session.shuffle_seed) ^ int(question.id)).shuffle(options)
    return options


def _item(session: PracticeSession, question: Question, index: int, *, reveal_answer: bool) -> PracticeSessionItem:
    answers = session.answers if isinstance(session.answers, dict) else {}
    state = answers.get(str(question.id))
    answered = state if isinstance(state, dict) else None
    return PracticeSessionItem(
        index=index,
        id=question.id,
        type=question.type,
        content=question.content,
        options=_ordered_options(question, session),
        answer=question.answer if reveal_answer or answered else None,
        explanation=question.explanation if reveal_answer or answered else None,
        # 来源与解析同进同出：未揭示解析时也不该透露它是 AI 写的。
        explanation_origin=(
            question.explanation_origin if reveal_answer or answered else None
        ),
        tags=list(question.tags or []),
        bank_id=question.bank_id,
        user_answer=answered.get("user_answer") if answered else None,
        correct=bool(answered.get("correct")) if answered and "correct" in answered else None,
    )


@router.post("", response_model=PracticeSessionSummary, status_code=status.HTTP_201_CREATED)
def create_practice_session(
    body: PracticeSessionCreate,
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    types = _normalise_types(body.types)
    invalid_types = [item for item in types if item not in VALID_TYPES]
    if invalid_types:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid question type: {invalid_types[0]}")
    if body.bank_id is not None and not db.query(QuestionBank.id).filter(QuestionBank.id == body.bank_id).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bank not found")

    now = now_beijing()
    # Serialize the expiry/count/create sequence per user.  PostgreSQL's
    # transaction-scoped advisory lock closes the race where two requests both
    # observe a slot and create sessions beyond the configured limit.  The lock
    # key is namespaced (AC-REV4-20): a bare user id shares one key space with
    # every other module that locks a raw integer, so an unrelated feature
    # could block this admission path without either side noticing.
    acquire_advisory_xact_lock(db, PRACTICE_SESSION_LOCK_NAMESPACE, int(user_id))
    # Expire stale rows before enforcing the per-user active-session limit.
    db.query(PracticeSession).filter(
        PracticeSession.user_id == user_id,
        PracticeSession.status == "active",
        PracticeSession.expires_at <= now,
    ).update({PracticeSession.status: "expired"}, synchronize_session=False)
    active_count = db.query(PracticeSession.id).filter(
        PracticeSession.user_id == user_id,
        PracticeSession.status == "active",
    ).count()
    if active_count >= settings.PRACTICE_SESSION_MAX_ACTIVE:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Too many active practice sessions")

    # The normal session path only needs IDs and types.  Keeping options and
    # answer keys out of this query is important for 1,000+ question banks:
    # page endpoints fetch the selected question body later.  Single-answer
    # and judge filters are pushed into PostgreSQL as well; only the legacy
    # ``exclude_all_correct_multi`` predicate still needs grading metadata.
    has_answer_filters = any((body.single_answer, body.exclude_all_correct_multi, body.judge_answer))
    requires_metadata_filters = bool(body.exclude_all_correct_multi)
    if requires_metadata_filters:
        query = db.query(Question.id, Question.type, Question.options, Question.answer)
    else:
        query = db.query(Question.id, Question.type)
    if types:
        query = query.filter(Question.type.in_(types))
    if body.bank_id is not None:
        query = query.filter(Question.bank_id == body.bank_id)
    single_filter = ",".join(body.single_answer or []) if isinstance(body.single_answer, list) else body.single_answer
    if body.single_answer and not requires_metadata_filters:
        letters = [item.strip().upper() for item in str(single_filter).split(",") if item.strip()]
        single_conditions = [
            Question.options[index].as_string() == Question.answer
            for letter in letters
            if len(letter) == 1 and (index := ord(letter) - ord("A")) >= 0
        ]
        single_match = or_(*single_conditions) if single_conditions else false()
        query = query.filter(or_(Question.type != "single", single_match))
    if body.judge_answer and not requires_metadata_filters:
        # 与判分/导入共用 answers.normalize_judge 的同义集合；SQL 侧用 func.upper
        # 兼容英文大小写（TRUE/true），中文不受 upper 影响。
        expected = normalize_judge(body.judge_answer)
        # 与 Python 侧 strip() 对称：先去掉 \r\n，再 trim 首尾空格（SQLite/PG 都支持）。
        normalized_answer = _normalized_answer_expr(Question.answer)
        if expected == "正确":
            judge_match = func.upper(normalized_answer).in_([v.upper() for v in JUDGE_TRUE_VALUES])
        elif expected == "错误":
            judge_match = func.upper(normalized_answer).in_([v.upper() for v in JUDGE_FALSE_VALUES])
        else:
            judge_match = None
        if judge_match is not None:
            query = query.filter(or_(Question.type != "judge", judge_match))
    candidates = query.all()
    if has_answer_filters and requires_metadata_filters:
        candidates = [
            question for question in candidates
            if _matches_answer_filters(question, single_filter, body.exclude_all_correct_multi, body.judge_answer)
        ]
    if body.order == "random":
        random.SystemRandom().shuffle(candidates)
    else:
        candidates.sort(key=lambda question: question.id)
    selected = candidates[: body.limit]
    question_ids = [int(question.id) for question in selected]
    question_types = [str(question.type) for question in selected]
    config: dict[str, Any] = {
        "types": types,
        "order": body.order,
        "bank_id": body.bank_id,
        "single_answer": body.single_answer or [],
        "exclude_all_correct_multi": body.exclude_all_correct_multi,
        "judge_answer": body.judge_answer,
        "shuffle_options": body.shuffle_options,
        "page_size": settings.PRACTICE_SESSION_PAGE_SIZE,
    }
    session = PracticeSession(
        user_id=user_id,
        mode=body.mode,
        question_ids=question_ids,
        question_types=question_types,
        config=config,
        answers={},
        shuffle_seed=random.SystemRandom().randint(1, 2_147_483_647),
        total_count=len(question_ids),
        status="active",
        expires_at=now + timedelta(minutes=settings.PRACTICE_SESSION_TTL_MINUTES),
        last_access_at=now,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return _summary(session)


@router.get("/{session_id}", response_model=PracticeSessionSummary)
def get_practice_session(
    session_id: int,
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    session = _session_or_404(session_id, user_id, db)
    db.commit()
    return _summary(session)


@router.get("/{session_id}/items", response_model=PracticeSessionItems)
def get_practice_session_items(
    session_id: int,
    offset: int = Query(0, ge=0),
    limit: int = Query(settings.PRACTICE_SESSION_PAGE_SIZE, ge=1, le=200),
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    session = _session_or_404(session_id, user_id, db)
    ids = [int(item) for item in (session.question_ids or [])]
    page_ids = ids[offset : offset + limit]
    questions = {
        question.id: question
        for question in db.query(Question).filter(Question.id.in_(page_ids)).all()
    } if page_ids else {}
    missing = [question_id for question_id in page_ids if question_id not in questions]
    if missing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Question {missing[0]} is no longer available")
    position = {question_id: offset + idx for idx, question_id in enumerate(page_ids)}
    items = [_item(session, questions[question_id], position[question_id], reveal_answer=session.mode == "browse") for question_id in page_ids]
    db.commit()
    return PracticeSessionItems(
        practice_session_id=session.id,
        offset=offset,
        limit=limit,
        total=len(ids),
        items=items,
    )


@router.post("/{session_id}/answers", response_model=PracticeAnswerResult)
def answer_practice_session_question(
    session_id: int,
    body: PracticeAnswerCreate,
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    # Serialize answers for a single session.  This makes the session answer
    # row the idempotency gate before any historical attempt or Wrong update
    # is created.
    session = _session_or_404(session_id, user_id, db, lock=True)
    if session.mode != "practice":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Browse sessions do not accept answers")
    ids = [int(item) for item in (session.question_ids or [])]
    if body.question_id not in ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Question is not part of this session")
    question = db.query(Question).filter(Question.id == body.question_id).first()
    if not question:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Question is no longer available")
    answers = session.answers if isinstance(session.answers, dict) else {}
    existing = answers.get(str(body.question_id))
    if isinstance(existing, dict) and "correct" in existing:
        db.commit()
        return PracticeAnswerResult(
            practice_session_id=session.id,
            question_id=question.id,
            correct=bool(existing["correct"]),
            answer=question.answer,
            explanation=question.explanation,
            explanation_origin=question.explanation_origin,
            user_answer=existing.get("user_answer", body.user_answer),
        )

    from app.api.v1.analysis import PracticeAnswerItem, PracticeRecord, _record_practice_attempt
    from app.services.answers import is_correct_answer
    from app.services.statistics_cache import invalidate_statistics_cache

    # The idempotency key is derived solely from server-owned identifiers;
    # ``body.event_id`` is intentionally ignored so a client cannot make two
    # submissions for the same session/question look distinct.
    event_id = f"practice-session-{session.id}-{question.id}"
    try:
        attempt, created = _record_practice_attempt(
            PracticeRecord(
                bank_id=session.config.get("bank_id") if isinstance(session.config, dict) else None,
                answers=[PracticeAnswerItem(question_id=question.id, user_answer=body.user_answer)],
            ),
            user_id,
            db,
            event_id=event_id,
            commit=False,
        )
    except Exception:
        db.rollback()
        raise
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Practice attempt could not be created")

    # An old event may predate the session answer row.  Rehydrate its exact
    # answer/correctness so retries remain idempotent without another grading
    # or Wrong mutation.
    correct = is_correct_answer(body.user_answer, question.answer, question.type)
    stored_user_answer = body.user_answer
    if not created:
        stored_user_answer = (attempt.answers or {}).get(str(question.id), body.user_answer)
        snapshot_item = next(
            (item for item in (attempt.question_snapshot or []) if int(item.get("id", -1)) == question.id),
            None,
        )
        if isinstance(snapshot_item, dict) and isinstance(snapshot_item.get("correct"), bool):
            correct = bool(snapshot_item["correct"])
        else:
            correct = is_correct_answer(stored_user_answer, question.answer, question.type)

    stored_answers = dict(session.answers or {}) if isinstance(session.answers, dict) else {}
    stored_answers[str(question.id)] = {"user_answer": stored_user_answer, "correct": correct}
    session.answers = stored_answers
    session.last_access_at = now_beijing()
    try:
        # PracticeAttempt, Wrong and this session answer are committed as one
        # transaction.  Any failure rolls all three back together.
        db.commit()
    except Exception:
        db.rollback()
        raise
    if created:
        # 只失效该用户看板，不清空其他用户的统计快照。
        invalidate_statistics_cache(user_id)
    return PracticeAnswerResult(
        practice_session_id=session.id,
        question_id=question.id,
        correct=correct,
        answer=question.answer,
        explanation=question.explanation,
        explanation_origin=question.explanation_origin,
        user_answer=stored_user_answer,
    )


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_practice_session(
    session_id: int,
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    session = db.query(PracticeSession).filter(
        PracticeSession.id == session_id,
        PracticeSession.user_id == user_id,
    ).first()
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Practice session not found")
    db.delete(session)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
