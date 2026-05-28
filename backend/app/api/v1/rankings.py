from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.core.database import get_db
from app.core.security import get_current_user_id
from app.models.attempt import Attempt
from app.models.practice_attempt import PracticeAttempt
from app.models.knowledge_supplement import KnowledgeSupplement
from app.models.user import User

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
        return [{"rank": i + 1, "username": r.username, "value": r.value, "detail": f"共{r.cnt}次练习", "suffix": "分"} for i, r in enumerate(rows)]

    if type == "avg_score":
        rows = (
            db.query(Attempt.user_id, User.username, func.avg(Attempt.score).label("value"), func.count(Attempt.id).label("cnt"))
            .join(User, Attempt.user_id == User.id)
            .group_by(Attempt.user_id, User.username)
            .order_by(func.avg(Attempt.score).desc(), Attempt.user_id)
            .all()
        )
        return [{"rank": i + 1, "username": r.username, "value": round(float(r.value), 1), "detail": f"共{r.cnt}次考试", "suffix": "分"} for i, r in enumerate(rows)]

    if type == "accuracy":
        rows = (
            db.query(
                PracticeAttempt.user_id, User.username,
                (func.sum(PracticeAttempt.correct_count) * 1.0 / func.nullif(func.sum(PracticeAttempt.total_count), 0)).label("value"),
                func.count(PracticeAttempt.id).label("cnt"),
            )
            .join(User, PracticeAttempt.user_id == User.id)
            .group_by(PracticeAttempt.user_id, User.username)
            .having(func.sum(PracticeAttempt.total_count) > 0)
            .order_by((func.sum(PracticeAttempt.correct_count) * 1.0 / func.nullif(func.sum(PracticeAttempt.total_count), 0)).desc(), PracticeAttempt.user_id)
            .all()
        )
        return [{"rank": i + 1, "username": r.username, "value": round(float(r.value) * 100, 1), "detail": f"共{r.cnt}次练习", "suffix": "%"} for i, r in enumerate(rows)]

    if type == "supplements":
        rows = (
            db.query(KnowledgeSupplement.user_id, User.username, func.count(KnowledgeSupplement.id).label("value"))
            .join(User, KnowledgeSupplement.user_id == User.id)
            .group_by(KnowledgeSupplement.user_id, User.username)
            .order_by(func.count(KnowledgeSupplement.id).desc(), KnowledgeSupplement.user_id)
            .all()
        )
        return [{"rank": i + 1, "username": r.username, "value": r.value, "suffix": "次"} for i, r in enumerate(rows)]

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
        return [{"rank": i + 1, "username": r.username, "value": r.value, "detail": f"考试{r.exam_cnt}次+练习{r.practice_cnt}次", "suffix": "次"} for i, r in enumerate(rows)]

    return []
