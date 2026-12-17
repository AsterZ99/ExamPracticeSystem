"""试卷题目选择与会话内容快照辅助（从 `api.v1.exams` 拆出）。

`_select_exam_questions` 的固定题序/随机抽题规则、`_snapshot_question` 的
不可变题目快照与 `_session_out` 的安全响应构造，都是独立于 HTTP 路由的
业务规则。路由层只负责鉴权与组装响应。
"""

from __future__ import annotations

import random

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.exam import Exam
from app.models.exam_section import ExamSection
from app.models.exam_session import ExamSession
from app.models.question import Question
from app.schemas.exam import ExamSessionOut
from app.schemas.question import ExamQuestionOut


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
        # 结果详情读的是快照：来源标记必须与快照里的解析文本同源。
        "explanation_origin": question.explanation_origin,
        "score": score,
        "tags": list(question.tags or []),
        "bank_id": question.bank_id,
    }


def _session_out(session: ExamSession, *, reused: bool = False) -> ExamSessionOut:
    """Build a safe session response without exposing answer keys."""
    snapshot = list(session.question_snapshot or [])
    return ExamSessionOut(
        session_id=session.id,
        exam_id=session.exam_id,
        started_at=session.started_at,
        expires_at=session.expires_at,
        reused=reused,
        status=session.status,
        revision=int(session.revision or 0),
        draft_answers=dict(session.draft_answers or {}),
        marked_question_ids=[int(item) for item in (session.marked_question_ids or [])],
        questions=[
            ExamQuestionOut.model_validate({**item, "answer": "", "explanation": None})
            for item in snapshot
        ],
    )


def _session_question_ids(session: ExamSession) -> set[int]:
    return {int(item) for item in (session.question_ids or [])}
