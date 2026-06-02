from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.core.database import get_db
from app.core.security import get_current_user_id
from app.models.attempt import Attempt
from app.models.practice_attempt import PracticeAttempt
from app.models.knowledge_supplement import KnowledgeSupplement
from app.models.user import User
from app.models.question import Question
from app.models.exam import Exam
from app.services.answers import is_correct_answer

router = APIRouter(prefix="/pk", tags=["rankings"])


def _iter_answer_items(answers: dict | None):
    for qid_str, user_answer in (answers or {}).items():
        try:
            yield int(qid_str), user_answer
        except (ValueError, TypeError):
            continue


@router.get("/rankings")
def global_rankings(
    type: str = Query("total_score"),
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _user_id: int = Depends(get_current_user_id),
):
    if type == "total_score":
        base = (
            db.query(Attempt.user_id, User.username, func.sum(Attempt.score).label("value"), func.count(Attempt.id).label("cnt"))
            .join(User, Attempt.user_id == User.id)
        )
        if bank_id is not None:
            base = base.join(Exam, Attempt.exam_id == Exam.id).filter(Exam.bank_id == bank_id)
        rows = base.group_by(Attempt.user_id, User.username).order_by(func.sum(Attempt.score).desc(), Attempt.user_id).all()
        data = [{"rank": i + 1, "username": r.username, "value": r.value, "detail": f"共{r.cnt}次考试", "suffix": "分"} for i, r in enumerate(rows)]
        return data[:10]

    if type == "avg_score":
        base = (
            db.query(Attempt.user_id, User.username, func.avg(Attempt.score).label("value"), func.count(Attempt.id).label("cnt"))
            .join(User, Attempt.user_id == User.id)
        )
        if bank_id is not None:
            base = base.join(Exam, Attempt.exam_id == Exam.id).filter(Exam.bank_id == bank_id)
        rows = base.group_by(Attempt.user_id, User.username).order_by(func.avg(Attempt.score).desc(), Attempt.user_id).all()
        data = [{"rank": i + 1, "username": r.username, "value": round(float(r.value), 1), "detail": f"共{r.cnt}次考试", "suffix": "分"} for i, r in enumerate(rows)]
        return data[:10]

    if type == "accuracy":
        exam_q = db.query(Attempt.user_id, Attempt.answers, User.username).join(User, Attempt.user_id == User.id)
        practice_q = db.query(PracticeAttempt.user_id, PracticeAttempt.answers, User.username).join(User, PracticeAttempt.user_id == User.id)
        if bank_id is not None:
            exam_q = exam_q.join(Exam, Attempt.exam_id == Exam.id).filter(Exam.bank_id == bank_id)
            practice_q = practice_q.filter(PracticeAttempt.bank_id == bank_id)
        exam_attempts = exam_q.all()
        practice_attempts = practice_q.all()
        if not exam_attempts and not practice_attempts:
            return []
        all_qids = set()
        for a in exam_attempts:
            for qid, _ in _iter_answer_items(a.answers):
                all_qids.add(qid)
        for p in practice_attempts:
            for qid, _ in _iter_answer_items(p.answers):
                all_qids.add(qid)
        questions = {q.id: q for q in db.query(Question).filter(Question.id.in_(list(all_qids))).all()}
        user_map: dict[int, dict] = {}
        for record in [*exam_attempts, *practice_attempts]:
            if record.user_id not in user_map:
                user_map[record.user_id] = {"username": record.username, "correct": 0, "total": 0}
            for qid, ua in _iter_answer_items(record.answers):
                q = questions.get(qid)
                if not q:
                    continue
                user_map[record.user_id]["total"] += 1
                if is_correct_answer(ua, q.answer, q.type):
                    user_map[record.user_id]["correct"] += 1

        combined = [(uid, d["username"], d["correct"], d["total"]) for uid, d in user_map.items() if d["total"] >= 10]
        combined.sort(key=lambda x: (-x[2] / x[3], x[0]))
        data = [
            {"rank": i + 1, "username": username, "value": round(correct / total * 100, 1), "detail": f"共{total}题", "suffix": "%"}
            for i, (_, username, correct, total) in enumerate(combined)
        ]
        return data[:10]

    if type == "supplements":
        rows = (
            db.query(KnowledgeSupplement.user_id, User.username, func.count(KnowledgeSupplement.id).label("value"))
            .join(User, KnowledgeSupplement.user_id == User.id)
            .group_by(KnowledgeSupplement.user_id, User.username)
            .order_by(func.count(KnowledgeSupplement.id).desc(), KnowledgeSupplement.user_id)
            .all()
        )
        data = [{"rank": i + 1, "username": r.username, "value": r.value, "suffix": "次"} for i, r in enumerate(rows)]
        return data[:10]

    if type == "attempts":
        practice_q = db.query(PracticeAttempt.user_id, func.coalesce(func.sum(PracticeAttempt.total_count), 0).label("cnt"))
        if bank_id is not None:
            practice_q = practice_q.filter(PracticeAttempt.bank_id == bank_id)
        practice_sub = practice_q.group_by(PracticeAttempt.user_id).subquery()
        rows = (
            db.query(
                User.id, User.username,
                func.coalesce(practice_sub.c.cnt, 0).label("practice_cnt"),
            )
            .outerjoin(practice_sub, User.id == practice_sub.c.user_id)
            .order_by(func.coalesce(practice_sub.c.cnt, 0).desc(), User.id)
            .all()
        )
        data = [{"rank": i + 1, "username": r.username, "value": r.practice_cnt, "detail": f"练习{r.practice_cnt}题", "suffix": "题"} for i, r in enumerate(rows)]
        return data[:10]

    if type == "activity":
        exam_q = db.query(Attempt.user_id, Attempt.answers, User.username).join(User, Attempt.user_id == User.id).all()
        practice_q = db.query(PracticeAttempt.user_id, PracticeAttempt.total_count, User.username).join(User, PracticeAttempt.user_id == User.id).all()
        user_map: dict[int, dict] = {}
        for r in exam_q:
            if r.user_id not in user_map:
                user_map[r.user_id] = {"username": r.username, "total": 0}
            user_map[r.user_id]["total"] += len(r.answers or {})
        for r in practice_q:
            if r.user_id not in user_map:
                user_map[r.user_id] = {"username": r.username, "total": 0}
            user_map[r.user_id]["total"] += r.total_count or 0
        combined = [(uid, d["username"], d["total"]) for uid, d in user_map.items() if d["total"] > 0]
        combined.sort(key=lambda x: (-x[2], x[0]))
        data = [{"rank": i + 1, "username": username, "value": total, "detail": f"共{total}题", "suffix": "题"} for i, (_, username, total) in enumerate(combined)]
        return data[:10]

    return []
