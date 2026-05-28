from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.core.database import get_db
from app.core.security import get_current_user_id
from app.models.attempt import Attempt
from app.models.practice_attempt import PracticeAttempt
from app.models.knowledge_supplement import KnowledgeSupplement
from app.models.user import User
from app.models.exam import Exam
from app.models.exam_section import ExamSection

router = APIRouter(prefix="/pk", tags=["rankings"])


@router.get("/rankings")
def global_rankings(
    type: str = Query("total_score"),
    db: Session = Depends(get_db),
    _user_id: int = Depends(get_current_user_id),
):
    if type == "total_score":
        rows = (
            db.query(Attempt.user_id, User.username, func.sum(Attempt.score).label("value"), func.count(Attempt.id).label("cnt"))
            .join(User, Attempt.user_id == User.id)
            .group_by(Attempt.user_id, User.username)
            .order_by(func.sum(Attempt.score).desc(), Attempt.user_id)
            .all()
        )
        data = [{"rank": i + 1, "username": r.username, "value": r.value, "detail": f"共{r.cnt}次练习", "suffix": "分"} for i, r in enumerate(rows)]
        return data[:10]

    if type == "avg_score":
        rows = (
            db.query(Attempt.user_id, User.username, func.avg(Attempt.score).label("value"), func.count(Attempt.id).label("cnt"))
            .join(User, Attempt.user_id == User.id)
            .group_by(Attempt.user_id, User.username)
            .order_by(func.avg(Attempt.score).desc(), Attempt.user_id)
            .all()
        )
        data = [{"rank": i + 1, "username": r.username, "value": round(float(r.value), 1), "detail": f"共{r.cnt}次考试", "suffix": "分"} for i, r in enumerate(rows)]
        return data[:10]

    if type == "accuracy":
        practice_rows = (
            db.query(
                PracticeAttempt.user_id,
                func.sum(PracticeAttempt.correct_count).label("correct"),
                func.sum(PracticeAttempt.total_count).label("total"),
            )
            .group_by(PracticeAttempt.user_id)
            .all()
        )
        practice_map = {r.user_id: {"correct": r.correct, "total": r.total} for r in practice_rows}

        exam_total_sub = (
            db.query(
                ExamSection.exam_id,
                func.sum(ExamSection.question_count * ExamSection.score_per_question).label("total_possible"),
            )
            .group_by(ExamSection.exam_id)
            .subquery()
        )
        exam_rows = (
            db.query(
                Attempt.user_id, User.username,
                func.sum(Attempt.score).label("correct"),
                func.sum(exam_total_sub.c.total_possible).label("total"),
            )
            .join(exam_total_sub, Attempt.exam_id == exam_total_sub.c.exam_id)
            .join(User, Attempt.user_id == User.id)
            .group_by(Attempt.user_id, User.username)
            .all()
        )
        exam_map = {}
        username_map = {}
        for r in exam_rows:
            exam_map[r.user_id] = {"correct": r.correct, "total": r.total}
            username_map[r.user_id] = r.username
        for uid, d in practice_map.items():
            if uid not in username_map:
                user = db.query(User).filter(User.id == uid).first()
                if user:
                    username_map[uid] = user.username

        all_ids = set(practice_map.keys()) | set(exam_map.keys())
        combined = []
        for uid in all_ids:
            total_correct = practice_map.get(uid, {}).get("correct", 0) + exam_map.get(uid, {}).get("correct", 0)
            total_questions = practice_map.get(uid, {}).get("total", 0) + exam_map.get(uid, {}).get("total", 0)
            if total_questions < 10:
                continue
            username = username_map.get(uid, f"用户{uid}")
            combined.append((uid, username, total_correct, total_questions))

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
        exam_sub = (
            db.query(Attempt.user_id, func.count(Attempt.id).label("cnt"))
            .group_by(Attempt.user_id)
            .subquery()
        )
        practice_sub = (
            db.query(PracticeAttempt.user_id, func.count(PracticeAttempt.id).label("cnt"))
            .group_by(PracticeAttempt.user_id)
            .subquery()
        )
        rows = (
            db.query(
                User.id, User.username,
                (func.coalesce(exam_sub.c.cnt, 0) + func.coalesce(practice_sub.c.cnt, 0)).label("value"),
                func.coalesce(exam_sub.c.cnt, 0).label("exam_cnt"),
                func.coalesce(practice_sub.c.cnt, 0).label("practice_cnt"),
            )
            .outerjoin(exam_sub, User.id == exam_sub.c.user_id)
            .outerjoin(practice_sub, User.id == practice_sub.c.user_id)
            .order_by((func.coalesce(exam_sub.c.cnt, 0) + func.coalesce(practice_sub.c.cnt, 0)).desc(), User.id)
            .all()
        )
        data = [{"rank": i + 1, "username": r.username, "value": r.value, "detail": f"考试{r.exam_cnt}次+练习{r.practice_cnt}次", "suffix": "次"} for i, r in enumerate(rows)]
        return data[:10]

    return []
