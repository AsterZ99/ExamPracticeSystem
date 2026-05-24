from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user_id
from app.models.attempt import Attempt
from app.models.user import User

router = APIRouter(prefix="/pk", tags=["rankings"])


@router.get("/rankings")
def global_rankings(db: Session = Depends(get_db), _user_id: int = Depends(get_current_user_id)):
    results = (
        db.query(Attempt.user_id, User.username, Attempt.score)
        .join(User, Attempt.user_id == User.id)
        .all()
    )
    agg: dict[int, dict] = {}
    for r in results:
        if r.user_id not in agg:
            agg[r.user_id] = {"user_id": r.user_id, "username": r.username, "total_score": 0, "attempts": 0}
        agg[r.user_id]["total_score"] += r.score
        agg[r.user_id]["attempts"] += 1
    sorted_users = sorted(agg.values(), key=lambda x: (-x["total_score"], x["user_id"]))
    return [
        {"rank": i + 1, **u}
        for i, u in enumerate(sorted_users)
    ]
