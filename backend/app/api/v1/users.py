from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    hash_password,
    verify_password,
    create_token,
    get_current_user_id,
    require_admin,
    get_current_user,
    require_self_or_admin,
)
from app.models.user import User
from app.models.password_reset_request import PasswordResetRequest
from app.schemas.user import UserCreate, AdminUserCreate, UserRoleUpdate, UserLogin, UserOut, ChangePassword, ForgotPassword
from app.services.answers import is_correct_answer

router = APIRouter(prefix="/users", tags=["users"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: UserCreate, db: Session = Depends(get_db)):
    if body.username == body.password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="用户名和密码不能相同")
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该用户名已被注册")
    user = User(username=body.username, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login")
def login(body: UserLogin, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="密码错误")
    token = create_token(user.id)
    return {"access_token": token, "token_type": "bearer", "user_id": user.id, "role": user.role}


@router.get("/me", response_model=UserOut)
def get_me(user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _=Depends(require_admin)):
    return db.query(User).order_by(User.id).all()


@router.post("/create", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user_by_admin(body: AdminUserCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    if body.username == body.password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="用户名和密码不能相同")
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该用户名已被注册")
    user = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.put("/{user_id}/role", response_model=UserOut)
def update_user_role(
    user_id: int,
    body: UserRoleUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if user_id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot change own role")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user.role = body.role
    db.commit()
    db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if user_id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete yourself")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    db.delete(user)
    db.commit()


@router.post("/forgot-password")
def forgot_password(body: ForgotPassword, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    existing = db.query(PasswordResetRequest).filter(
        PasswordResetRequest.username == body.username,
        PasswordResetRequest.status == "pending",
    ).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="已有待处理的申请，请联系管理员")
    req = PasswordResetRequest(username=body.username)
    db.add(req)
    db.commit()
    return {"message": "申请已提交，请联系管理员重置密码", "request_id": req.id}


@router.get("/admin/password-reset-requests")
def list_reset_requests(db: Session = Depends(get_db), _=Depends(require_admin)):
    return db.query(PasswordResetRequest).order_by(PasswordResetRequest.created_at.desc()).all()


@router.put("/admin/password-reset-requests/{request_id}")
def process_reset_request(
    request_id: int,
    body: AdminUserCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    req = db.query(PasswordResetRequest).filter(PasswordResetRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="申请不存在")
    user = db.query(User).filter(User.username == body.username).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    user.password_hash = hash_password(body.password)
    req.status = "done"
    req.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    return {"message": "密码已重置"}


@router.put("/admin/users/{user_id}/reset-password")
def admin_reset_password(
    user_id: int,
    body: AdminUserCreate,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    user.password_hash = hash_password(body.password)
    db.commit()
    return {"message": "密码已重置"}


@router.put("/me/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: ChangePassword,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(body.old_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="旧密码不正确")
    user.password_hash = hash_password(body.new_password)
    db.commit()


@router.get("/{user_id}/dashboard")
def dashboard(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    require_self_or_admin(user_id, current_user)
    from app.models.attempt import Attempt
    from app.models.practice_attempt import PracticeAttempt
    from app.models.wrong import Wrong
    from app.models.question import Question

    def iter_answer_items(answers: dict | None):
        for qid_str, user_answer in (answers or {}).items():
            try:
                yield int(qid_str), user_answer
            except (ValueError, TypeError):
                continue

    attempts = db.query(Attempt).filter(Attempt.user_id == user_id).order_by(Attempt.timestamp.desc()).all()
    total = len(attempts)
    wrong_count = db.query(Wrong).filter(Wrong.user_id == user_id).count()

    scores = [a.score for a in attempts]
    avg_score = round(sum(scores) / total, 1) if total else 0.0
    highest_score = max(scores) if scores else 0
    total_score = sum(scores)

    practice_attempts = db.query(PracticeAttempt).filter(PracticeAttempt.user_id == user_id).all()
    all_qids = set()
    for record in [*attempts, *practice_attempts]:
        for qid, _ in iter_answer_items(record.answers):
            all_qids.add(qid)
    type_stats = {}
    if all_qids:
        questions = {q.id: q for q in db.query(Question).filter(Question.id.in_(list(all_qids))).all()}
        for record in [*attempts, *practice_attempts]:
            for qid, ua in iter_answer_items(record.answers):
                q = questions.get(qid)
                if not q:
                    continue
                if q.type not in type_stats:
                    type_stats[q.type] = {"correct": 0, "total": 0}
                type_stats[q.type]["total"] += 1
                if is_correct_answer(ua, q.answer, q.type):
                    type_stats[q.type]["correct"] += 1

    total_correct = sum(s["correct"] for s in type_stats.values())
    total_questions = sum(s["total"] for s in type_stats.values())

    practice_total = sum(p.total_count for p in practice_attempts)

    accuracy = round(total_correct / total_questions * 100, 1) if total_questions else 0.0

    return {
        "total_attempts": total,
        "practice_questions": practice_total,
        "accuracy": accuracy,
        "wrong_count": wrong_count,
        "avg_score": avg_score,
        "highest_score": highest_score,
        "total_score": total_score,
        "type_stats": type_stats,
        "score_history": [{"attempt_id": a.id, "exam_id": a.exam_id, "score": a.score, "time": a.timestamp.isoformat()} for a in attempts[:20]],
    }
