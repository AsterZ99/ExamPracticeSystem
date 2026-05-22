from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.v1 import router as api_router
from app.core.database import engine, SessionLocal, Base
from app.core.security import hash_password
from app.models.user import User
import app.models  # noqa: F401 - register models


def _migrate():
    """Add missing columns for existing databases."""
    with engine.connect() as conn:
        for sql in (
            "ALTER TABLE exams ADD COLUMN duration_minutes INTEGER DEFAULT 30",
            "ALTER TABLE exams ADD COLUMN creator_id INTEGER REFERENCES users(id)",
            "ALTER TABLE exams ADD COLUMN is_official BOOLEAN DEFAULT FALSE",
        ):
            try:
                conn.execute(text(sql))
                conn.commit()
            except Exception:
                conn.rollback()


def _seed_admin():
    db: Session = SessionLocal()
    try:
        if not db.query(User).filter(User.role == "admin").first():
            db.add(User(username="admin", password_hash=hash_password("admin123"), role="admin"))
            db.commit()
            print("Default admin created (admin / admin123)")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _migrate()
    _seed_admin()
    yield


app = FastAPI(title="Exam Practice System", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.get("/health")
def health():
    return {"status": "ok"}
