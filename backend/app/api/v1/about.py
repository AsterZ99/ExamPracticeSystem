import time
import platform
from datetime import datetime

import psutil
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import text

from app.core.database import get_db, engine
from app.core.security import get_current_user, require_admin
from app.core.time import BEIJING_TZ
from app.models.user import User
from app.models.question_bank import QuestionBank
from app.models.question import Question
from app.models.exam import Exam
from app.models.attempt import Attempt
from app.models.practice_attempt import PracticeAttempt
from sqlalchemy import func

router = APIRouter(prefix="/about", tags=["about"])

_process_start_time = time.time()
_BACKEND_VERSION = "1.0.0"
_ABOUT_CACHE_TTL_SECONDS = 5.0
_about_cache: tuple[float, dict] | None = None

_BUILD_TIME = "unknown"
try:
    with open("/app/build_info.txt") as f:
        raw = f.read().strip()
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=BEIJING_TZ)
    bjt = dt.astimezone(BEIJING_TZ)
    _BUILD_TIME = bjt.strftime("%Y-%m-%d %H:%M:%S")
except Exception:
    _BUILD_TIME = "development"


@router.get("")
def get_about(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    global _about_cache
    now = time.monotonic()
    if _about_cache is not None and now - _about_cache[0] < _ABOUT_CACHE_TTL_SECONDS:
        return _about_cache[1]

    base = {
        "build_time": _BUILD_TIME,
        "stats": {
            "users": db.query(User).count(),
            "question_banks": db.query(QuestionBank).count(),
            "questions": db.query(Question).count(),
            "exams": db.query(Exam).count(),
            "attempts": db.query(Attempt).count(),
            "practice_questions": db.query(func.coalesce(func.sum(PracticeAttempt.total_count), 0)).scalar(),
        },
        "tech_stack": {
            "backend": {"language": "Python", "version": platform.python_version(), "framework": "FastAPI", "orm": "SQLAlchemy", "auth": "JWT + bcrypt"},
            "frontend": {"language": "TypeScript", "framework": "Vue 3", "ui": "Element Plus", "state": "Pinia", "build": "Vite"},
            "infra": {"database": "PostgreSQL 16", "server": "Uvicorn", "proxy": "Nginx", "container": "Docker Compose", "package_backend": "uv", "package_frontend": "pnpm"},
        },
    }
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    base["system"] = {
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "hostname": platform.node(),
        "uptime_seconds": int(time.time() - _process_start_time),
        # A non-blocking sample keeps the home page responsive. The endpoint
        # is refreshed every five seconds and cached for the same interval.
        "cpu": {"percent": psutil.cpu_percent(interval=None), "cores": psutil.cpu_count(logical=True), "physical_cores": psutil.cpu_count(logical=False)},
        "memory": {"total": mem.total, "available": mem.available, "percent": mem.percent, "used": mem.used},
        "disk": {"total": disk.total, "free": disk.free, "percent": disk.percent, "used": disk.used},
    }
    _about_cache = (now, base)
    return base


@router.get("/health")
def get_health(_=Depends(require_admin)):
    db_status = "disconnected"
    db_ping_ms = None
    try:
        start = time.perf_counter()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_ping_ms = round((time.perf_counter() - start) * 1000, 1)
        db_status = "connected"
    except Exception:
        db_status = "error"

    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    uptime = int(time.time() - _process_start_time)

    return {
        "status": "healthy" if db_status == "connected" else "degraded",
        "database": {"status": db_status, "ping_ms": db_ping_ms},
        "backend": {
            "version": _BACKEND_VERSION,
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "hostname": platform.node(),
            "uptime_seconds": uptime,
            "startup_time": datetime.fromtimestamp(_process_start_time, tz=BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        },
        "system": {
            "cpu": {"percent": psutil.cpu_percent(interval=0.3), "cores": psutil.cpu_count(logical=True), "physical_cores": psutil.cpu_count(logical=False)},
            "memory": {"total": mem.total, "available": mem.available, "percent": mem.percent, "used": mem.used},
            "disk": {"total": disk.total, "free": disk.free, "percent": disk.percent, "used": disk.used},
        },
    }
