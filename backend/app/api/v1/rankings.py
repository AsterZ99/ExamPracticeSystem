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
from app.services.answers import is_correct_answer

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
        user_map: dict[int, dict] = {}
        for r in practice_rows:
            user_map[r.user_id] = {"username": r.username, "correct": r.correct, "total": r.total}

        exam_attempts = db.query(Attempt.user_id, Attempt.answers, User.username).join(User, Attempt.user_id == User.id).all()
        if exam_attempts:
            all_qids = set()
            for a in exam_attempts:
                for k in a.answers.keys():
                    try:
                        all_qids.add(int(k))
                    except (ValueError, TypeError):
                        pass
            questions = {q.id: q for q in db.query(Question).filter(Question.id.in_(list(all_qids))).all()}
            for a in exam_attempts:
                if a.user_id not in user_map:
                    user_map[a.user_id] = {"username": a.username, "correct": 0, "total": 0}
                elif "username" not in user_map[a.user_id] or not user_map[a.user_id]["username"]:
                    user_map[a.user_id]["username"] = a.username
                for qid_str, ua in a.answers.items():
                    q = questions.get(int(qid_str))
                    if not q:
                        continue
                    user_map[a.user_id]["total"] += 1
                    if is_correct_answer(ua, q.answer, q.type):
                        user_map[a.user_id]["correct"] += 1

        combined = []
        for uid, d in user_map.items():
            total_correct = d["correct"]
            total_questions = d["total"]
            if total_questions < 10:
                continue
            combined.append((uid, d["username"], total_correct, total_questions))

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
