from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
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
from app.schemas.user import UserCreate, AdminUserCreate, UserRoleUpdate, UserLogin, UserOut, ChangePassword, ForgotPassword, ResetPassword
from app.services.answers import is_correct_answer
from app.services.notifications import create_notification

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
    return {
        "access_token": token,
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
    req.reviewed_at = datetime.now(timezone.utc)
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
    from app.models.wrong import Wrong
    from app.models.question import Question
    from app.models.question_bank import QuestionBank
    from app.models.exam import Exam

    def iter_answer_items(answers: dict | None):
        for qid_str, user_answer in (answers or {}).items():
            try:
                yield int(qid_str), user_answer
            except (ValueError, TypeError):
                continue

    practice_attempts = db.query(PracticeAttempt).filter(PracticeAttempt.user_id == user_id).all()
    practice_total = sum(p.total_count for p in practice_attempts)

    all_exam_attempts = db.query(Attempt).filter(Attempt.user_id == user_id).order_by(Attempt.timestamp.desc()).all()

    # Global stats across all banks
    global_total_attempts = len(all_exam_attempts)
    global_scores = [a.score for a in all_exam_attempts]
    global_avg_score = round(sum(global_scores) / global_total_attempts, 1) if global_total_attempts else 0.0
    global_highest_score = max(global_scores) if global_scores else 0
    global_total_score = sum(global_scores)
    global_wrong_count = db.query(Wrong).filter(Wrong.user_id == user_id).count()

    global_all_qids = set()
    for record in [*all_exam_attempts, *practice_attempts]:
        for qid, _ in iter_answer_items(record.answers):
            global_all_qids.add(qid)
    global_type_stats = {}
    if global_all_qids:
        questions_map = {q.id: q for q in db.query(Question).filter(Question.id.in_(list(global_all_qids))).all()}
        for record in [*all_exam_attempts, *practice_attempts]:
            for qid, ua in iter_answer_items(record.answers):
                q = questions_map.get(qid)
                if not q:
                    continue
                if q.type not in global_type_stats:
                    global_type_stats[q.type] = {"correct": 0, "total": 0}
                global_type_stats[q.type]["total"] += 1
                if is_correct_answer(ua, q.answer, q.type):
                    global_type_stats[q.type]["correct"] += 1
    global_total_correct = sum(s["correct"] for s in global_type_stats.values())
    global_total_questions = sum(s["total"] for s in global_type_stats.values())
    global_accuracy = round(global_total_correct / global_total_questions * 100, 1) if global_total_questions else 0.0

    banks = db.query(QuestionBank).order_by(QuestionBank.sort_order, QuestionBank.id).all()

    wrong_by_bank = dict(
        db.query(Question.bank_id, func.count(Wrong.id))
        .join(Question, Wrong.question_id == Question.id)
        .filter(Wrong.user_id == user_id)
        .group_by(Question.bank_id)
        .all()
    )

    bank_stats = []
    for bank in banks:
        bank_exam_attempts = (
            db.query(Attempt)
            .join(Exam, Attempt.exam_id == Exam.id)
            .filter(Attempt.user_id == user_id, Exam.bank_id == bank.id)
            .order_by(Attempt.timestamp.desc())
            .all()
        )
        bank_practice_attempts = [p for p in practice_attempts if p.bank_id == bank.id]

        total_attempts = len(bank_exam_attempts)
        scores = [a.score for a in bank_exam_attempts]
        avg_score = round(sum(scores) / total_attempts, 1) if total_attempts else 0.0
        highest_score = max(scores) if scores else 0
        total_score = sum(scores)

        all_qids = set()
        for record in [*bank_exam_attempts, *bank_practice_attempts]:
            for qid, _ in iter_answer_items(record.answers):
                all_qids.add(qid)

        type_stats = {}
        if all_qids:
            sub_questions_map = {q.id: q for q in db.query(Question).filter(Question.id.in_(list(all_qids))).all()}
            for record in [*bank_exam_attempts, *bank_practice_attempts]:
                for qid, ua in iter_answer_items(record.answers):
                    q = sub_questions_map.get(qid)
                    if not q:
                        continue
                    if q.type not in type_stats:
                        type_stats[q.type] = {"correct": 0, "total": 0}
                    type_stats[q.type]["total"] += 1
                    if is_correct_answer(ua, q.answer, q.type):
                        type_stats[q.type]["correct"] += 1

        total_correct = sum(s["correct"] for s in type_stats.values())
        total_questions = sum(s["total"] for s in type_stats.values())
        accuracy = round(total_correct / total_questions * 100, 1) if total_questions else 0.0

        bank_practice_qs = sum(p.total_count for p in bank_practice_attempts)

        bank_stats.append({
            "bank_id": bank.id,
            "bank_name": bank.name,
            "practice_questions": bank_practice_qs,
            "total_attempts": total_attempts,
            "wrong_count": wrong_by_bank.get(bank.id, 0),
            "accuracy": accuracy,
            "avg_score": avg_score,
            "highest_score": highest_score,
            "total_score": total_score,
            "type_stats": type_stats,
            "score_history": [{"attempt_id": a.id, "exam_id": a.exam_id, "score": a.score, "time": a.timestamp.isoformat()} for a in bank_exam_attempts[:20]],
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
