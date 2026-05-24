from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.v1 import router as api_router
from app.core.database import engine, SessionLocal, Base
from app.core.security import hash_password
from app.models.user import User
from app.models.question_bank import QuestionBank
import app.models  # noqa: F401 - register models

logger = logging.getLogger(__name__)


def _migrate():
    """Add missing columns for existing databases."""
    with engine.connect() as conn:
        for sql in (
            "ALTER TABLE exams ADD COLUMN duration_minutes INTEGER DEFAULT 30",
            "ALTER TABLE exams ADD COLUMN creator_id INTEGER REFERENCES users(id)",
            "ALTER TABLE exams ADD COLUMN is_official BOOLEAN DEFAULT FALSE",
            "ALTER TABLE questions ADD COLUMN bank_id INTEGER REFERENCES question_banks(id)",
            "ALTER TABLE exams ADD COLUMN bank_id INTEGER REFERENCES question_banks(id)",
            "ALTER TABLE question_banks ADD COLUMN source_config JSON",
        ):
            try:
                conn.execute(text(sql))
                conn.commit()
                logger.info("Applied startup migration: %s", sql)
            except SQLAlchemyError as exc:
                conn.rollback()
                message = str(exc).lower()
                if "already exists" in message or "duplicate column" in message:
                    logger.debug("Startup migration already applied: %s", sql)
                    continue
                logger.warning("Startup migration skipped after failure: %s", sql, exc_info=True)

    db: Session = SessionLocal()
    try:
        default_bank = db.query(QuestionBank).filter(QuestionBank.name == "默认题库").first()
        if not default_bank:
            default_bank = QuestionBank(name="默认题库", description="系统自动创建的默认题库")
            db.add(default_bank)
            db.commit()
            db.refresh(default_bank)
        with engine.connect() as conn:
            conn.execute(text("UPDATE questions SET bank_id = :bid WHERE bank_id IS NULL"), {"bid": default_bank.id})
            conn.execute(text("UPDATE exams SET bank_id = :bid WHERE bank_id IS NULL"), {"bid": default_bank.id})
            conn.commit()
    except SQLAlchemyError:
        logger.warning("Failed to backfill default question bank", exc_info=True)
    finally:
        db.close()


def _seed_admin():
    db: Session = SessionLocal()
    try:
        if not db.query(User).filter(User.role == "admin").first():
            db.add(User(username="admin", password_hash=hash_password("admin123"), role="admin"))
            db.commit()
            logger.info("Default admin created (admin / admin123)")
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
