from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from alembic import command
from alembic.config import Config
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


def _run_alembic_migrations():
    alembic_cfg = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    command.upgrade(alembic_cfg, "head")
    logger.info("Alembic migrations up to head")


def _backfill_default_bank():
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
    _run_alembic_migrations()
    _backfill_default_bank()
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
