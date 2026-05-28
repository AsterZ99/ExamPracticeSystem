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
        data = [{"rank": i + 1, "username": r.username, "value": r.value, "detail": f"共{r.cnt}次考试", "suffix": "分"} for i, r in enumerate(rows)]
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
                PracticeAttempt.user_id, User.username,
                func.sum(PracticeAttempt.correct_count).label("correct"),
                func.sum(PracticeAttempt.total_count).label("total"),
            )
            .join(User, PracticeAttempt.user_id == User.id)
            .group_by(PracticeAttempt.user_id, User.username)
            .all()
        )
        practice_map = {r.user_id: {"username": r.username, "correct": r.correct, "total": r.total} for r in practice_rows}

        exam_total_sub = (
            db.query(
                ExamSection.exam_id,
                func.sum(ExamSection.question_count * ExamSection.score_per_question).label("total_possible"),
                func.sum(ExamSection.question_count).label("total_questions"),
            )
            .group_by(ExamSection.exam_id)
            .subquery()
        )
        exam_rows = (
            db.query(
                Attempt.user_id, Attempt.score, User.username,
                exam_total_sub.c.total_possible,
                exam_total_sub.c.total_questions,
            )
            .join(exam_total_sub, Attempt.exam_id == exam_total_sub.c.exam_id)
            .join(User, Attempt.user_id == User.id)
            .all()
        )
        exam_user: dict[int, dict] = {}
        username_map: dict[int, str] = {}
        for r in exam_rows:
            username_map[r.user_id] = r.username
            if r.user_id not in exam_user:
                exam_user[r.user_id] = {"correct": 0.0, "total": 0}
            if r.total_possible and r.total_possible > 0:
                estimated_correct = r.score * r.total_questions / r.total_possible
                exam_user[r.user_id]["correct"] += estimated_correct
                exam_user[r.user_id]["total"] += r.total_questions

        for uid, d in practice_map.items():
            if uid not in username_map:
                username_map[uid] = d["username"]

        all_ids = set(practice_map.keys()) | set(exam_user.keys())
        combined = []
        for uid in all_ids:
            pc = practice_map.get(uid, {}).get("correct", 0)
            pt = practice_map.get(uid, {}).get("total", 0)
            ec = exam_user.get(uid, {}).get("correct", 0.0)
            et = exam_user.get(uid, {}).get("total", 0)
            total_correct = pc + ec
            total_questions = pt + et
            if total_questions < 10:
                continue
            username = username_map.get(uid, f"用户{uid}")
            combined.append((uid, username, total_correct, total_questions, pt, et))

        combined.sort(key=lambda x: (-x[2] / x[3], x[0]))
        data = [
            {
                "rank": i + 1, "username": username,
                "value": round(correct / total * 100, 1),
                "detail": f"练习{pt}题+考试{int(et)}题" if pt and et else (f"练习{pt}题" if pt else f"考试{int(et)}题"),
                "suffix": "%",
            }
            for i, (_, username, correct, total, pt, et) in enumerate(combined)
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
