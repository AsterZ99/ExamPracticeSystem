import csv
import io
import random

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import func

from app.core.database import get_db
from app.core.security import get_current_user, get_current_user_id
from app.models.exam import Exam
from app.models.exam_section import ExamSection
from app.models.question import Question
from app.models.attempt import Attempt
from app.models.wrong import Wrong
from app.services.answers import update_wrong_on_correct, update_wrong_on_incorrect
from app.schemas.exam import ExamCreate, ExamOut, ExamUpdate, VisibilityUpdate
from app.schemas.question import QuestionOut
from app.schemas.attempt import AttemptSubmit, AttemptOut, AttemptResult, QuestionResult
from app.models.user import User
from app.services.answers import is_correct_answer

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
        create_time=exam.create_time,
        bank_id=exam.bank_id,
        sections=exam.sections if hasattr(exam, "sections") and exam.sections else [],
    )


def _shuffled_question_out(q: Question) -> QuestionOut:
    """返回选项已打乱的 QuestionOut（仅 single/multiple 且选项数 > 2 时打乱）。"""
    out = QuestionOut.model_validate(q)
    if q.type in ("single", "multiple") and q.options and len(q.options) > 2:
        shuffled = list(q.options)
        random.shuffle(shuffled)
        out.options = shuffled
    return out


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

    section_types = [s.question_type for s in body.sections]
    if len(section_types) != len(set(section_types)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Duplicate question_type in sections")

    total = sum(s.question_count * s.score_per_question for s in body.sections)
    if total != 100:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Total score must be 100, got {total}")

    for s in body.sections:
        q_filter = [Question.type == s.question_type]
        if body.bank_id:
            q_filter.append(Question.bank_id == body.bank_id)
        count = db.query(Question).filter(*q_filter).count()
        if count < s.question_count:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"Not enough '{s.question_type}' questions in bank (need {s.question_count}, have {count})")

    exam = Exam(
        name=body.name,
        duration_minutes=body.duration_minutes,
        creator_id=user_id,
        visibility=visibility,
        bank_id=body.bank_id,
        shuffle_options=body.shuffle_options,
    )
    db.add(exam)
    db.flush()

    for s in body.sections:
        db.add(ExamSection(
            exam_id=exam.id,
            question_type=s.question_type,
            question_count=s.question_count,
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


@router.get("/{exam_id}/questions", response_model=list[QuestionOut])
def get_exam_questions(exam_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    _ensure_exam_visible(exam, current_user)

    sections = db.query(ExamSection).filter(ExamSection.exam_id == exam_id).all()
    if sections:
        questions: list[Question] = []
        for sec in sections:
            q_filter = [Question.type == sec.question_type]
            if exam.bank_id:
                q_filter.append(Question.bank_id == exam.bank_id)
            qs = (
                db.query(Question)
                .filter(*q_filter)
                .order_by(func.random())
                .limit(sec.question_count)
                .all()
            )
            questions.extend(qs)
    elif exam.question_ids:
        questions = db.query(Question).filter(Question.id.in_(exam.question_ids)).all()
        id_order = {qid: i for i, qid in enumerate(exam.question_ids)}
        questions.sort(key=lambda q: id_order.get(q.id, 0))
    else:
        return []

    if exam.shuffle_options:
        return [_shuffled_question_out(q) for q in questions]
    return questions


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

    question_ids = body.question_ids or exam.question_ids or []
    if not question_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No questions in this exam")

    sections = {s.question_type: s for s in db.query(ExamSection).filter(ExamSection.exam_id == exam_id).all()}
    questions = db.query(Question).filter(Question.id.in_(question_ids)).all()
    q_map = {q.id: q for q in questions}

    details: list[QuestionResult] = []
    score = 0
    total_score = 0

    for qid in question_ids:
        question = q_map.get(qid)
        if not question:
            continue

        section = sections.get(question.type)
        per_q_score = section.score_per_question if section else question.score
        total_score += per_q_score

        raw_user_answer = body.answers.get(str(qid), "")
        if isinstance(raw_user_answer, list):
            # 多选题序列化为逗号分隔文本用于展示（判分仍用原始值）
            ua = ", ".join(str(item) for item in raw_user_answer)
        else:
            ua = str(raw_user_answer).strip()
        correct = is_correct_answer(raw_user_answer, question.answer, question.type)

        # Only record wrong/correct for questions the user actually answered
        has_answer = bool(ua)
        if question.type == "multiple":
            has_answer = isinstance(raw_user_answer, list) and len(raw_user_answer) > 0

        if has_answer:
            if correct:
                score += per_q_score
                wrong_record = db.query(Wrong).filter(Wrong.user_id == user_id, Wrong.question_id == qid).first()
                update_wrong_on_correct(user_id, qid, wrong_record, db)
            else:
                wrong_record = db.query(Wrong).filter(Wrong.user_id == user_id, Wrong.question_id == qid).first()
                update_wrong_on_incorrect(user_id, qid, wrong_record, db)

        details.append(QuestionResult(
            question_id=qid, correct=correct,
            user_answer=ua, correct_answer=question.answer,
            score=per_q_score,
        ))

    attempt = Attempt(user_id=user_id, exam_id=exam_id, answers=body.answers, score=score)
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
    results = (
        db.query(Attempt.user_id, Attempt.score, Attempt.timestamp, User.username)
        .join(User, Attempt.user_id == User.id)
        .filter(Attempt.exam_id == exam_id)
        .order_by(Attempt.score.desc(), Attempt.timestamp.asc())
        .all()
    )
    return [
        {"rank": i + 1, "user_id": r.user_id, "username": r.username, "score": r.score, "time": r.timestamp.isoformat()}
        for i, r in enumerate(results)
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
    if body.name is not None:
        exam.name = body.name
    if body.duration_minutes is not None:
        exam.duration_minutes = body.duration_minutes
    db.commit()
    db.refresh(exam)
    return _exam_to_out(exam)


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
    from app.models.attempt import Attempt
    from app.models.exam_section import ExamSection
    db.query(ExamSection).filter(ExamSection.exam_id == exam_id).delete()
    db.query(Attempt).filter(Attempt.exam_id == exam_id).delete()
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
    from app.models.question import Question

    attempts = db.query(Attempt).filter(Attempt.exam_id == exam_id).order_by(Attempt.timestamp.asc()).all()
    if not attempts:
        output = io.StringIO()
        output.write("\uFEFF")
        output.write("暂无提交记录\n")
        return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=exam_{exam_id}_results.csv"})

    user_ids = list(set(a.user_id for a in attempts))
    users = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()}

    question_ids = set()
    for a in attempts:
        if a.answers:
            question_ids.update(int(k) for k in a.answers)
    questions = {q.id: q for q in db.query(Question).filter(Question.id.in_(question_ids)).all()}

    scores_by_user: dict[int, list[int]] = {}
    accuracy_by_user: dict[int, dict] = {}
    for a in attempts:
        scores_by_user.setdefault(a.user_id, []).append(a.score)
        if a.user_id not in accuracy_by_user:
            accuracy_by_user.setdefault(a.user_id, {"correct": 0, "total": 0})
        if a.answers:
            for qid_str, ua in a.answers.items():
                qid = int(qid_str)
                q = questions.get(qid)
                if q:
                    accuracy_by_user[a.user_id]["total"] += 1
                    # 直接传原始值：多选题为列表，str() 会破坏归一化判分
                    if is_correct_answer(ua, q.answer, q.type):
                        accuracy_by_user[a.user_id]["correct"] += 1

    all_scores = [a.score for a in attempts]
    exam_avg = round(sum(all_scores) / len(all_scores), 1)

    output = io.StringIO()
    output.write("\uFEFF")
    writer = csv.writer(output)
    writer.writerow(["试卷平均分", exam_avg])
    writer.writerow([])
    writer.writerow(["用户名", "总分", "平均分", "正确率"])

    for a in attempts:
        user = users.get(a.user_id)
        username = user.username if user else str(a.user_id)
        user_scores = scores_by_user.get(a.user_id, [])
        user_avg = round(sum(user_scores) / len(user_scores), 1) if user_scores else 0.0
        acc = accuracy_by_user.get(a.user_id)
        rate = f"{round(acc['correct'] / acc['total'] * 100, 1)}%" if acc and acc["total"] else "0%"
        writer.writerow([username, a.score, user_avg, rate])

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=exam_{exam_id}_results.csv"},
    )
