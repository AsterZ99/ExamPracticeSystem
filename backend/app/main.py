from contextlib import asynccontextmanager
import asyncio
import logging
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from app.api.v1 import router as api_router
from app.api.mcp import router as mcp_router
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.core.logging_config import setup_logging
from app.core.config import settings
from app.models.user import User
from app.services.exam_sessions import expire_active_sessions_once
import app.models  # noqa: F401 - register models

setup_logging()
logger = logging.getLogger(__name__)


def _run_alembic_migrations():
    alembic_cfg = Config(Path(__file__).resolve().parent.parent / "alembic.ini")
    command.upgrade(alembic_cfg, "head")
    logger.info("Alembic migrations up to head")


def _seed_admin():
    db: Session = SessionLocal()
    try:
        if not db.query(User).filter(User.role == "admin").first():
            db.add(User(
                username="admin",
                password_hash=hash_password(settings.ADMIN_PASSWORD),
                role="admin",
                must_change_password=True,
            ))
            db.commit()
            logger.info("Default admin created; password must be changed on first login")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _run_alembic_migrations()
    _seed_admin()
    stop_event = asyncio.Event()

    async def expire_loop() -> None:
        while not stop_event.is_set():
            try:
                finalized = await asyncio.to_thread(expire_active_sessions_once)
                if finalized:
                    logger.info("Finalized %s timed-out exam sessions", finalized)
            except Exception:
                logger.exception("Exam session expiry sweep failed")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=30)
            except asyncio.TimeoutError:
                continue

    expiry_task = asyncio.create_task(expire_loop(), name="exam-session-expiry")
    try:
        yield
    finally:
        stop_event.set()
        await expiry_task


app = FastAPI(title="Exam Practice System", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # 分页总数走响应头（`x-total-count`），浏览器的 CORS 默认**不暴露**非安全列表
    # 里的响应头 —— 不显式暴露的话，前端读到的永远是 undefined（曾表现为练习/背题
    # 配置页「题目数量」恒为 1 题，只能练 1 道题）。
    expose_headers=["x-total-count", "x-total"],
)


_QUIET_REQUEST_PATHS = {"/api/v1/about/health", "/api/v1/about/health/logs", "/api/v1/about/health/logs/export"}
_UPLOAD_PATH_PREFIXES = (
    "/api/v1/questions/import",
    "/api/v1/questions/convert-word",
)


@app.middleware("http")
async def reject_oversized_upload_requests(request: Request, call_next):
    """Fail fast on known-sized upload requests before multipart parsing.

    The Content-Length includes multipart headers and form fields, so allow a
    small envelope around the configured file limit.  Chunked requests still
    receive the authoritative check in ``upload_limits.read_limited``.
    """
    if request.url.path.startswith(_UPLOAD_PATH_PREFIXES):
        raw_length = request.headers.get("content-length")
        if raw_length:
            try:
                content_length = int(raw_length)
            except ValueError:
                content_length = 0
            if content_length > settings.UPLOAD_MAX_BYTES + 256 * 1024:
                return JSONResponse(
                    status_code=413,
                    content={
                        "detail": {
                            "code": "UPLOAD_TOO_LARGE",
                            "message": "上传请求超过允许大小",
                            "context": {"max_bytes": settings.UPLOAD_MAX_BYTES},
                        }
                    },
                )
    return await call_next(request)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()

    try:
        response = await call_next(request)
        elapsed = time.perf_counter() - start
        log_msg = f"{request.method} {request.url.path} -> {response.status_code} ({elapsed:.2f}s)"
        if request.url.path not in _QUIET_REQUEST_PATHS or response.status_code >= 400:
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
# MCP 端点不在 /api/v1 下（§10.1：端点就是 /mcp），鉴权走 Bearer 令牌而非会话 Cookie。
app.include_router(mcp_router)


@app.get("/health")
def health():
    return {"status": "ok"}
