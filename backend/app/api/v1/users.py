from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import hash_password, verify_password, create_token, get_current_user_id
from app.models.user import User
from app.schemas.user import UserCreate, UserLogin, UserOut

router = APIRouter(prefix="/users", tags=["users"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: UserCreate, db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists")
    user = User(username=body.username, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login")
def login(body: UserLogin, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    token = create_token(user.id)
    return {"access_token": token, "token_type": "bearer", "user_id": user.id, "role": user.role}


@router.get("/me", response_model=UserOut)
def get_me(user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.get("/{user_id}/dashboard")
def dashboard(user_id: int, db: Session = Depends(get_db)):
    from app.models.attempt import Attempt
    from app.models.wrong import Wrong
    attempts = db.query(Attempt).filter(Attempt.user_id == user_id).all()
    total = len(attempts)
    correct = sum(1 for a in attempts if a.score > 0)
    accuracy = round(correct / total * 100, 1) if total else 0.0
    wrong_count = db.query(Wrong).filter(Wrong.user_id == user_id).count()
    return {
        "total_attempts": total,
        "accuracy": accuracy,
        "wrong_count": wrong_count,
        "score_history": [{"exam_id": a.exam_id, "score": a.score, "time": a.timestamp.isoformat()} for a in attempts[-20:]],
    }
