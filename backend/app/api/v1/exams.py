import csv
import io
import random
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import func

from app.core.database import get_db
from app.core.security import get_current_user, get_current_user_id
from app.core.time import now_beijing
from app.models.exam import Exam
from app.models.exam_section import ExamSection
from app.models.question import Question
from app.models.attempt import Attempt
from app.models.exam_session import ExamSession
from app.models.wrong import Wrong
from app.services.answers import update_wrong_on_correct, update_wrong_on_incorrect
from app.schemas.exam import ExamCreate, ExamOut, ExamUpdate, ExamSessionOut, VisibilityUpdate
from app.schemas.question import ExamQuestionOut, QuestionOut
from app.schemas.attempt import AttemptSubmit, AttemptOut, AttemptResult, QuestionResult
from app.models.user import User
from app.services.answers import is_correct_answer
from app.services.history import historical_answered_items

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


def _available_question_counts(db: Session, bank_id: int | None, question_types: list[str]) -> dict[str, int]:
    query = db.query(Question.type, func.count(Question.id)).filter(Question.type.in_(question_types))
    if bank_id is not None:
        query = query.filter(Question.bank_id == bank_id)
    return {question_type: int(count) for question_type, count in query.group_by(Question.type).all()}


def _auto_compose_counts(
    sections: list,
    available_counts: dict[str, int],
) -> list[int]:
    """Find positive per-type counts whose weighted total is exactly 100.

    The bounded dynamic program keeps every configured type in the paper,
    respects the available question count, and prefers the solution with the
    largest number of questions.  The target is small and fixed (100), so
    this remains cheap even for large question banks.
    """
    target = 100
    states: dict[int, tuple[int, ...]] = {0: ()}
    for section in sections:
        available = available_counts.get(section.question_type, 0)
        max_count = min(available, target // section.score_per_question)
        if max_count < 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"自动组卷题库中没有可用的 '{section.question_type}' 题目",
            )

        next_states: dict[int, tuple[int, ...]] = {}
        for previous_total, previous_counts in states.items():
            for question_count in range(1, max_count + 1):
                total = previous_total + question_count * section.score_per_question
                if total > target:
                    break
                candidate = previous_counts + (question_count,)
                current = next_states.get(total)
                if current is None or (sum(candidate), candidate) > (sum(current), current):
                    next_states[total] = candidate
        states = next_states

    counts = states.get(target)
    if counts is None:
        configured = ", ".join(
            f"{section.question_type}={section.score_per_question}分/题" for section in sections
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"自动组卷无法按当前分值凑成100分（{configured}），请调整题型或每题分值",
        )
    return list(counts)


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


def _select_exam_questions(exam: Exam, db: Session) -> list[tuple[Question, int]]:
    """Select one immutable question set and its exam-owned scores."""
    sections = db.query(ExamSection).filter(ExamSection.exam_id == exam.id).all()
    entries: list[tuple[Question, int]] = []

    # Legacy/imported exams keep a fixed question_ids list.  Their score map
    # was migrated onto the exam itself; never read a score from Question.
    if exam.question_ids:
        question_ids = list(exam.question_ids)
        if len(question_ids) != len(set(question_ids)):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Exam contains duplicate question IDs")
        questions = db.query(Question).filter(Question.id.in_(question_ids)).all()
        question_map = {question.id: question for question in questions}
        missing = [question_id for question_id in question_ids if question_id not in question_map]
        if missing:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Question not found: {missing[0]}")
        if exam.bank_id is not None:
            mismatched = [
                question_id
                for question_id in question_ids
                if question_map[question_id].bank_id != exam.bank_id
            ]
            if mismatched:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Exam question does not belong to the exam bank")

        score_map = exam.question_score_map if isinstance(exam.question_score_map, dict) else {}
        section_scores: dict[str, set[int]] = {}
        for section in sections:
            section_scores.setdefault(section.question_type, set()).add(section.score_per_question)
        for question_id in question_ids:
            question = question_map[question_id]
            raw_score = score_map.get(str(question_id))
            if raw_score is None:
                candidates = section_scores.get(question.type, set())
                if len(candidates) != 1:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="该固定试卷缺少题目分值配置，请重新组卷",
                    )
                raw_score = next(iter(candidates))
            try:
                score = int(raw_score)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="试卷分值配置无效") from exc
            if score < 1:
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="试卷分值配置无效")
            entries.append((question, score))
        return entries

    if sections:
        for section in sections:
            q_filter = [Question.type == section.question_type]
            if exam.bank_id is not None:
                q_filter.append(Question.bank_id == exam.bank_id)
            selected = (
                db.query(Question)
                .filter(*q_filter)
                .order_by(func.random())
                .limit(section.question_count)
                .all()
            )
            if len(selected) != section.question_count:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"试卷题目不足：{section.question_type} 需要 {section.question_count} 题，实际只有 {len(selected)} 题",
                )
            entries.extend((question, section.score_per_question) for question in selected)
    return entries


def _snapshot_question(question: Question, score: int, shuffle_options: bool) -> dict:
    options = list(question.options) if question.options else None
    if shuffle_options and question.type in ("single", "multiple") and options and len(options) > 2:
        random.shuffle(options)
    return {
        "id": question.id,
        "type": question.type,
        "content": question.content,
        "options": options,
        "answer": question.answer,
        "explanation": question.explanation,
        "score": score,
        "tags": list(question.tags or []),
        "bank_id": question.bank_id,
    }


def _ensure_exam_visible(exam: Exam, user: User) -> None:
    if user.role == "admin":
        return
    if exam.visibility in ("official", "shared") or exam.creator_id == user.id:
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to access this exam")


@router.get("", response_model=list[ExamOut])
def list_exams(
    user_id: int = Depends(get_current_user_id),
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


@router.post("", response_model=ExamOut, status_code=status.HTTP_201_CREATED)
def create_exam(
    body: ExamCreate,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()

    visibility = body.visibility
    if visibility == "official" and (not user or user.role != "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only admin can create official exams")

    resolved_sections = _resolve_exam_sections(
        db,
        body.bank_id,
        body.sections,
        body.auto_compose,
    )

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
def get_exam(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)
    return _exam_to_out(exam)


@router.get("/{exam_id}/questions", response_model=list[ExamQuestionOut])
def get_exam_questions(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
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
    current_user: User = Depends(get_current_user),
):
    """Create a server-owned exam session and freeze its question set."""
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)

    entries = _select_exam_questions(exam, db)
    if not entries:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No questions in this exam")

    started_at = now_beijing()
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
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return ExamSessionOut(
        session_id=session.id,
        exam_id=exam.id,
        started_at=session.started_at,
        expires_at=session.expires_at,
        # Do not expose answer keys or explanations before submission. The
        # server keeps both in the session snapshot and returns them below.
        questions=[
            ExamQuestionOut.model_validate({**item, "answer": "", "explanation": None})
            for item in snapshot
        ],
    )


@router.post("/{exam_id}/submit", response_model=AttemptResult)
def submit_exam(
    exam_id: int,
    body: AttemptSubmit,
    user_id: int = Depends(get_current_user_id),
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
    if exam_session.submitted_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam session has already been submitted")

    question_ids = list(exam_session.question_ids or [])
    if not question_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No questions in this exam session")
    if len(question_ids) != len(set(question_ids)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Exam session contains duplicate question IDs")
    if body.question_ids != question_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Submitted question IDs do not match the exam session")
    unknown_answers = set(body.answers) - {str(question_id) for question_id in question_ids}
    if unknown_answers:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Answers contain questions outside the exam session")

    snapshot = list(exam_session.question_snapshot or [])
    snapshot_map = {int(item["id"]): item for item in snapshot}
    if set(snapshot_map) != set(question_ids):
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Exam session snapshot is invalid")

    now = now_beijing()
    expires_at = exam_session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=now.tzinfo)
    if now >= expires_at:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Exam session has expired")
    exam_session.submitted_at = now

    details: list[QuestionResult] = []
    attempt_snapshot = []
    score = 0
    total_score = 0

    for qid in question_ids:
        question = snapshot_map[qid]
        question_type = question["type"]
        per_q_score = int(question.get("score") or 1)
        total_score += per_q_score

        raw_user_answer = body.answers.get(str(qid), "")
        if raw_user_answer is None:
            ua = ""
        elif isinstance(raw_user_answer, list):
            # 多选题序列化为逗号分隔文本用于展示（判分仍用原始值）
            ua = ", ".join(str(item) for item in raw_user_answer)
        else:
            ua = str(raw_user_answer).strip()
        correct = is_correct_answer(raw_user_answer, question["answer"], question_type)

        # Only record wrong/correct for questions the user actually answered
        has_answer = bool(ua)
        if question_type == "multiple":
            has_answer = isinstance(raw_user_answer, list) and len(raw_user_answer) > 0

        if has_answer:
            if correct:
                score += per_q_score
                wrong_record = db.query(Wrong).filter(Wrong.user_id == user_id, Wrong.question_id == qid).with_for_update().first()
                update_wrong_on_correct(user_id, qid, wrong_record, db)
            else:
                wrong_record = db.query(Wrong).filter(Wrong.user_id == user_id, Wrong.question_id == qid).with_for_update().first()
                update_wrong_on_incorrect(user_id, qid, wrong_record, db)

        # Store the submitted answer and verdict alongside the question data.
        # Historical results must not depend on a later question edit.
        attempt_snapshot.append({
            **question,
            "user_answer": raw_user_answer,
            "correct": correct,
        })

        details.append(QuestionResult(
            question_id=qid, correct=correct,
            user_answer=ua, correct_answer=question["answer"],
            score=per_q_score if correct else 0,
            max_score=per_q_score,
            explanation=question.get("explanation"),
        ))

    attempt = Attempt(
        user_id=user_id,
        user_id_snapshot=user_id,
        username_snapshot=current_user.username,
        exam_id=exam_id,
        exam_name_snapshot=exam.name,
        answers=body.answers,
        score=score,
        total_score=total_score,
        question_ids=question_ids,
        question_snapshot=attempt_snapshot,
        session_id=exam_session.id,
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return AttemptResult(attempt_id=attempt.id, score=score, total=total_score, details=details)


@router.get("/{exam_id}/results", response_model=list[AttemptOut])
def get_results(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)
    q_filter = [Attempt.exam_id == exam_id]
    if current_user.role != "admin":
        q_filter.append(Attempt.user_id == current_user.id)
    return db.query(Attempt).filter(*q_filter).order_by(Attempt.timestamp.desc()).all()


@router.get("/{exam_id}/rankings")
def get_rankings(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)
    attempts = db.query(Attempt).filter(Attempt.exam_id == exam_id).order_by(Attempt.timestamp.asc(), Attempt.id.asc()).all()
    user_names = {u.id: u.username for u in db.query(User).all()}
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
            "username": attempt.username_snapshot or user_names.get(attempt.user_id, f"用户#{attempt.user_id or '已删除'}"),
            "score": attempt.score,
            "time": attempt.timestamp.isoformat() if attempt.timestamp else None,
        }
        for i, attempt in enumerate(ranked)
    ]


@router.patch("/{exam_id}/visibility", response_model=ExamOut)
def update_visibility(
    exam_id: int,
    body: VisibilityUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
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
    current_user: User = Depends(get_current_user),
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
        resolved_sections = _resolve_exam_sections(
            db,
            exam.bank_id,
            body.sections,
            auto_compose,
        )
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
    current_user: User = Depends(get_current_user),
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
def export_exam_results(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only admin can export results")
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")

    from app.services.answers import is_correct_answer

    attempts = db.query(Attempt).filter(Attempt.exam_id == exam_id).order_by(Attempt.timestamp.asc()).all()
    if not attempts:
        output = io.StringIO()
        output.write("\uFEFF")
        output.write("暂无提交记录\n")
        return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=exam_{exam_id}_results.csv"})

    user_ids = list(set(a.user_id for a in attempts if a.user_id is not None))
    users = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()}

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
        user = users.get(a.user_id) if a.user_id is not None else None
        username = a.username_snapshot or (user.username if user else f"用户#{a.user_id or '已删除'}")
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
