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
from app.core import maintenance
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.core.logging_config import setup_logging
from app.core.config import settings
from app.models.user import User
from app.services import db_backup
from app.services.exam_sessions import expire_active_sessions_once
import app.models  # noqa: F401 - register models

setup_logging()
logger = logging.getLogger(__name__)


def _alembic_config() -> Config:
    return Config(Path(__file__).resolve().parent.parent / "alembic.ini")


def _prepare_database_on_startup() -> None:
    """Q147：空库直接初始化；已有库落后于 head 时**先备份再迁移**。

    备份失败即中止启动（fail-stop）：没有可用回退点就不动生产库。迁移本身
    失败时后端不会起来（管理页面不可用），请用命令行 ``scripts/restore.sh``
    回放 pre-migration 备份，或排除故障后重启（启动会重试迁移）。
    """

    if settings.DATABASE_URL.lower().startswith("sqlite"):
        # 测试/轻量环境不跑 PostgreSQL 迁移链。
        return

    interrupted = db_backup.restore_in_progress()
    if interrupted is not None:
        raise RuntimeError(
            "检测到未完成的数据库恢复标记（备份目录 .restore-in-progress.json）："
            f"上次恢复没有正常结束（{interrupted}）。为避免在半恢复的库上继续迁移，"
            "启动已中止。请人工确认数据库状态并清理该标记后再启动。"
        )

    head = db_backup.head_revision()
    if head is None:
        raise RuntimeError("无法确定 alembic head revision")
    current = db_backup.current_revision()

    if current is None:
        logger.info("空库：初始化迁移到 head %s", head)
        command.upgrade(_alembic_config(), "head")
        logger.info("Alembic migrations up to head")
        return

    if current == head:
        logger.info("数据库已是 head %s，无需迁移", head)
        return

    if settings.AUTO_BACKUP_BEFORE_MIGRATION:
        # 迁移失败重启循环时不必每次全量 dump：同一 from→to 已有完整备份就复用。
        # 取舍（审计 2026-11-30）：若上次失败后有人手工改过数据，这个回退点不含那些改动；
        # 需要每次取新快照时把 AUTO_BACKUP_REUSE 置 false。
        existing = db_backup.find_backup(current, head) if settings.AUTO_BACKUP_REUSE else None
        if existing is not None:
            logger.warning(
                "复用已有迁移前备份 %s（若上次失败后手工改过数据，此回退点不含这些改动）",
                existing["id"],
            )
        else:
            info = db_backup.create_backup(
                "pre-migration", from_revision=current, to_revision=head
            )
            logger.info("迁移前自动备份完成：%s（%d 字节）", info["id"], info["size_bytes"])
    else:
        logger.warning(
            "AUTO_BACKUP_BEFORE_MIGRATION=false：跳过迁移前备份（迁移失败将没有回退点）"
        )

    logger.info("开始迁移 %s -> %s", current, head)
    command.upgrade(_alembic_config(), "head")
    logger.info("迁移完成 %s -> %s", current, head)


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
    _prepare_database_on_startup()
    _seed_admin()
    stop_event = asyncio.Event()

    async def expire_loop() -> None:
        while not stop_event.is_set():
            try:
                # Q148：恢复期间 public schema 会被重建，后台清扫不能继续加行锁/写库。
                if maintenance.is_maintenance():
                    await asyncio.sleep(1)
                    continue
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

@app.middleware("http")
async def maintenance_guard(request: Request, call_next):
    """Q147：数据库恢复期间，除登录/恢复接口/健康检查外一律 503。

    该中间件先于 CORS 添加，因此 CORS 位于外层，503 响应同样带跨域头，
    前端能读到结构化错误而不是一个 CORS 失败。
    """

    if request.method == "OPTIONS":
        return await call_next(request)
    if maintenance.is_maintenance() and not maintenance.is_allowed_path(request.url.path):
        return JSONResponse(
            status_code=503,
            content={
                "detail": {
                    "code": "MAINTENANCE",
                    "message": "系统维护中（数据库恢复），请稍后重试",
                }
            },
        )
    return await call_next(request)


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
