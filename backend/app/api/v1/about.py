import time
import platform
from datetime import datetime, timezone

import psutil
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session
from sqlalchemy import text
from sqlalchemy import func, inspect as sa_inspect

from app.core.database import get_db, engine
from app.core.security import require_admin
from app.core.logging_config import format_recent_logs, get_recent_logs
from app.core.time import BEIJING_TZ, now_beijing
from app.models.user import User
from app.models.question_bank import QuestionBank
from app.models.question import Question
from app.models.exam import Exam
from app.models.attempt import Attempt
from app.models.practice_attempt import PracticeAttempt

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


def _read_release_commit() -> str:
    """Read the immutable build identity baked into the image (AUD9-03).

    ``backend/Dockerfile`` writes ``RELEASE_BUILD_COMMIT`` (a build ARG) to
    ``/app/release_build_commit.txt``; outside a release image (development)
    the file does not exist and the value says so explicitly instead of
    pretending to be a build.
    """

    try:
        with open("/app/release_build_commit.txt", encoding="utf-8") as f:
            value = f.read().strip()
        return value or "unknown"
    except OSError:
        return "development"


_RELEASE_COMMIT = _read_release_commit()


def _collect_release_identity(db: Session) -> dict:
    """Read-only identity binding used by the release service check (AUD9-03).

    Returns the connected database name, the current Alembic revision and
    the immutable build identity, so ``release_check --phase service`` can
    verify it is talking to the instance that just finished the database
    phase.  Both queries are strictly read-only; a missing ``alembic_version``
    table (development/SQLite) yields ``None`` instead of an error.
    """

    db_name: str | None = None
    revision: str | None = None
    try:
        with engine.connect() as conn:
            inspector = sa_inspect(conn)
            if inspector.has_table("alembic_version"):
                revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            if conn.dialect.name == "postgresql":
                db_name = conn.execute(text("SELECT current_database()")).scalar()
    except Exception:
        db_name = None
        revision = None
    return {
        "database": {"name": db_name, "revision": revision},
        "backend": {
            "version": _BACKEND_VERSION,
            "build_commit": _RELEASE_COMMIT,
            "build_time": _BUILD_TIME,
        },
    }


@router.get("")
def get_about(db: Session = Depends(get_db), _=Depends(require_admin)):
    """Admin-only: hostname / OS / python version / uptime / CPU, memory, disk
    details / tech-stack versions / site-wide counts are operational data and
    must not be exposed to ordinary users.

    ``_about_cache`` is a process-wide cache without a role dimension.  The
    admin gate runs as a dependency *before* this handler, so only an admin
    can ever populate or read it -- there is no cross-role cache leak.
    """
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
    db_timezone = None
    current_clock = now_beijing()
    try:
        start = time.perf_counter()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            # Expose the session timezone so an administrator can distinguish
            # an actual clock problem from a display/conversion problem.
            if engine.dialect.name == "postgresql":
                db_timezone = conn.execute(text("SHOW TIME ZONE")).scalar()
        db_ping_ms = round((time.perf_counter() - start) * 1000, 1)
        db_status = "connected"
    except Exception:
        db_status = "error"

    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    uptime = int(time.time() - _process_start_time)

    return {
        "status": "healthy" if db_status == "connected" else "degraded",
        "database": {"status": db_status, "ping_ms": db_ping_ms, "timezone": db_timezone},
        "backend": {
            "version": _BACKEND_VERSION,
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "hostname": platform.node(),
            "uptime_seconds": uptime,
            "startup_time": datetime.fromtimestamp(_process_start_time, tz=BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        },
        "clock": {
            "timezone": BEIJING_TZ.key,
            "now": current_clock.isoformat(),
            # Protocol/diagnostic reference only; both values describe the
            # same instant and make accidental double conversion observable.
            "utc_now": current_clock.astimezone(timezone.utc).isoformat(),
        },
        "system": {
            "cpu": {"percent": psutil.cpu_percent(interval=None), "cores": psutil.cpu_count(logical=True), "physical_cores": psutil.cpu_count(logical=False)},
            "memory": {"total": mem.total, "available": mem.available, "percent": mem.percent, "used": mem.used},
            "disk": {"total": disk.total, "free": disk.free, "percent": disk.percent, "used": disk.used},
        },
    }


@router.get("/release-identity")
def get_release_identity(db: Session = Depends(get_db), _=Depends(require_admin)):
    """Read-only release identity binding (AUD9-03): database name, Alembic
    revision and immutable build identity for the release service check."""
    return _collect_release_identity(db)


@router.get("/health/logs")
def get_health_logs(
    limit: int = Query(200, ge=1, le=5000),
    _=Depends(require_admin),
):
    """Return recent backend logs for the administrator health page."""
    return {"items": get_recent_logs(limit), "limit": limit}


@router.get("/health/logs/export")
def export_health_logs(
    limit: int = Query(1000, ge=1, le=5000),
    _=Depends(require_admin),
):
    """Download a bounded text export; logs are never read from the host."""
    filename = datetime.now(BEIJING_TZ).strftime("backend-logs-%Y%m%d-%H%M%S.log")
    return Response(
        content=format_recent_logs(limit),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
