from contextlib import asynccontextmanager
import logging
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.v1 import router as api_router
from app.core.database import engine, SessionLocal
from app.core.security import hash_password
from app.core.logging_config import setup_logging
from app.models.user import User
from app.models.question_bank import QuestionBank
import app.models  # noqa: F401 - register models

setup_logging()
logger = logging.getLogger(__name__)


def _run_alembic_migrations():
    alembic_cfg = Config(Path(__file__).resolve().parent.parent / "alembic.ini")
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


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    body = None
    try:
        # Read body for logging (only if small enough, avoid huge file uploads)
        ct = request.headers.get("content-type", "")
        if "multipart" not in ct and "octet-stream" not in ct:
            body = await request.json() if request.method in ("POST", "PUT", "PATCH") else None
    except Exception:
        pass

    try:
        response = await call_next(request)
        elapsed = time.perf_counter() - start
        log_msg = f"{request.method} {request.url.path} -> {response.status_code} ({elapsed:.2f}s)"
        if response.status_code >= 500:
            logger.error(log_msg)
        elif response.status_code >= 400:
            logger.warning(log_msg)
        else:
            logger.info(log_msg)
        return response
    except Exception as exc:
        elapsed = time.perf_counter() - start
        logger.exception(f"{request.method} {request.url.path} -> 500 ({elapsed:.2f}s) unhandled: {exc}")
        return JSONResponse(status_code=500, content={"detail": f"服务器内部错误: {type(exc).__name__}"})


app.include_router(api_router)


@app.get("/health")
def health():
    return {"status": "ok"}
