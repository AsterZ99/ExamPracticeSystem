from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.time import now_beijing
from app.core.security import (
    hash_password,
    verify_password,
    create_token,
    create_refresh_token,
    decode_token,
    get_current_user_id,
    require_admin,
    get_current_user,
    require_self_or_admin,
)
from app.models.user import User
from app.models.password_reset_request import PasswordResetRequest
from app.schemas.user import UserCreate, AdminUserCreate, UserRoleUpdate, UserLogin, RefreshTokenRequest, UserOut, ChangePassword, ForgotPassword, ResetPassword
from app.services.notifications import create_notification
from app.services.history import historical_answered_items, item_correct, record_bank_id, record_bank_name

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
    refresh_token = create_refresh_token(user.id)
    return {
        "access_token": token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user_id": user.id,
        "role": user.role,
        "must_change_password": user.must_change_password,
    }


@router.post("/refresh")
def refresh_access_token(body: RefreshTokenRequest, db: Session = Depends(get_db)):
    user_id = decode_token(body.refresh_token, expected_type="refresh")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return {
        "access_token": create_token(user.id),
        "refresh_token": create_refresh_token(user.id),
        "token_type": "bearer",
        "user_id": user.id,
        "role": user.role,
        "must_change_password": user.must_change_password,
    }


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
    db.flush()
    admins = db.query(User).filter(User.role == "admin").all()
    for admin in admins:
        create_notification(
            db,
            user_id=admin.id,
            notification_type="password_reset_requested",
            title="收到密码重置申请",
            content=f"用户 {body.username} 提交了密码重置申请，请在用户管理中处理。",
            related_type="password_reset_request",
            related_id=req.id,
            link="/admin/users",
        )
    db.commit()
    return {"message": "申请已提交，请联系管理员重置密码", "request_id": req.id}


@router.get("/admin/password-reset-requests")
def list_reset_requests(db: Session = Depends(get_db), _=Depends(require_admin)):
    return db.query(PasswordResetRequest).order_by(PasswordResetRequest.created_at.desc()).all()


@router.put("/admin/password-reset-requests/{request_id}")
def process_reset_request(
    request_id: int,
    body: ResetPassword,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    req = db.query(PasswordResetRequest).filter(PasswordResetRequest.id == request_id).with_for_update().first()
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="申请不存在")
    if req.status != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该申请已处理")
    user = db.query(User).filter(User.username == req.username).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    user.password_hash = hash_password(body.password)
    user.must_change_password = True
    req.status = "done"
    req.reviewed_at = now_beijing()
    db.commit()
    return {"message": "密码已重置"}


@router.put("/admin/users/{user_id}/reset-password")
def admin_reset_password(
    user_id: int,
    body: ResetPassword,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    user.password_hash = hash_password(body.password)
    user.must_change_password = True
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
    user.must_change_password = False
    db.commit()


@router.get("/{user_id}/dashboard")
def dashboard(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    require_self_or_admin(user_id, current_user)
    from app.models.attempt import Attempt
    from app.models.practice_attempt import PracticeAttempt
    from app.models.question_bank import QuestionBank
    practice_attempts = db.query(PracticeAttempt).filter(
        or_(PracticeAttempt.user_id == user_id, PracticeAttempt.user_id_snapshot == user_id)
    ).all()
    all_exam_attempts = db.query(Attempt).filter(
        or_(Attempt.user_id == user_id, Attempt.user_id_snapshot == user_id)
    ).order_by(Attempt.timestamp.desc()).all()
    record_items: list[tuple[Attempt | PracticeAttempt, list]] = [
        (record, list(historical_answered_items(record)))
        for record in [*all_exam_attempts, *practice_attempts]
    ]
    practice_total = sum(
        len(items) for record, items in record_items if isinstance(record, PracticeAttempt)
    )
    global_total_attempts = len(all_exam_attempts)
    global_scores = [a.score or 0 for a in all_exam_attempts]
    global_avg_score = round(sum(global_scores) / global_total_attempts, 1) if global_total_attempts else 0.0
    global_highest_score = max(global_scores) if global_scores else 0
    global_total_score = sum(global_scores)
    global_type_stats: dict[str, dict[str, int]] = {}
    wrong_by_bank: dict[int | None, set[int]] = {}
    for record, items in record_items:
        for qid, item, user_answer, fallback_correct in items:
            question_type = item.get("type")
            if not isinstance(question_type, str):
                continue
            stats = global_type_stats.setdefault(question_type, {"correct": 0, "total": 0})
            stats["total"] += 1
            correct = item_correct(item, user_answer) if item.get("answer") is not None else fallback_correct
            if correct:
                stats["correct"] += 1
            else:
                wrong_by_bank.setdefault(record_bank_id(record, item), set()).add(qid)
    global_total_correct = sum(s["correct"] for s in global_type_stats.values())
    global_total_questions = sum(s["total"] for s in global_type_stats.values())
    global_accuracy = round(global_total_correct / global_total_questions * 100, 1) if global_total_questions else 0.0
    global_wrong_count = len(set().union(*wrong_by_bank.values())) if wrong_by_bank else 0

    bank_map: dict[int | None, dict] = {
        bank.id: {"bank_id": bank.id, "bank_name": bank.name, "sort_order": bank.sort_order}
        for bank in db.query(QuestionBank).order_by(QuestionBank.sort_order, QuestionBank.id).all()
    }
    bank_record_items: dict[int | None, dict[int, list]] = {}
    for record, items in record_items:
        for qid, item, user_answer, fallback_correct in items:
            bid = record_bank_id(record, item)
            if bid not in bank_map:
                bank_map[bid] = {"bank_id": bid, "bank_name": record_bank_name(record, item) or "已删除题库", "sort_order": 10**9}
            record_map = bank_record_items.setdefault(bid, {})
            grouped = record_map.setdefault(id(record), [record, []])
            grouped[1].append((qid, item, user_answer, fallback_correct))

    bank_stats = []
    for bank in sorted(bank_map.values(), key=lambda value: (value["sort_order"], value["bank_id"] or 0)):
        bank_id = bank["bank_id"]
        bank_records = [
            (pair[0], pair[1])
            for pair in bank_record_items.get(bank_id, {}).values()
        ]
        type_stats: dict[str, dict[str, int]] = {}
        wrong_questions: set[int] = set()
        for _record, items in bank_records:
            for qid, item, user_answer, fallback_correct in items:
                qt = item.get("type")
                if not isinstance(qt, str):
                    continue
                stats = type_stats.setdefault(qt, {"correct": 0, "total": 0})
                stats["total"] += 1
                correct = item_correct(item, user_answer) if item.get("answer") is not None else fallback_correct
                if correct:
                    stats["correct"] += 1
                else:
                    wrong_questions.add(qid)
        exam_records = [record for record, _ in bank_records if isinstance(record, Attempt)]
        scores = [record.score or 0 for record in exam_records]
        total_correct = sum(value["correct"] for value in type_stats.values())
        total_questions = sum(value["total"] for value in type_stats.values())
        bank_stats.append({
            "bank_id": bank_id,
            "bank_name": bank["bank_name"],
            "practice_questions": sum(len(items) for record, items in bank_records if isinstance(record, PracticeAttempt)),
            "total_attempts": len(exam_records),
            "wrong_count": len(wrong_questions),
            "accuracy": round(total_correct / total_questions * 100, 1) if total_questions else 0.0,
            "avg_score": round(sum(scores) / len(scores), 1) if scores else 0.0,
            "highest_score": max(scores) if scores else 0,
            "total_score": sum(scores),
            "type_stats": type_stats,
            "score_history": [
                {"attempt_id": record.id, "exam_id": record.exam_id, "score": record.score, "time": record.timestamp.isoformat()}
                for record in sorted(exam_records, key=lambda item: item.timestamp or datetime.min.replace(tzinfo=timezone.utc), reverse=True)[:20]
            ],
        })

    return {
        "practice_questions": practice_total,
        "global": {
            "practice_questions": practice_total,
            "total_attempts": global_total_attempts,
            "wrong_count": global_wrong_count,
            "accuracy": global_accuracy,
            "avg_score": global_avg_score,
            "highest_score": global_highest_score,
            "total_score": global_total_score,
            "type_stats": global_type_stats,
            "score_history": [{"attempt_id": a.id, "exam_id": a.exam_id, "score": a.score, "time": a.timestamp.isoformat()} for a in all_exam_attempts[:20]],
        },
        "banks": bank_stats,
    }
