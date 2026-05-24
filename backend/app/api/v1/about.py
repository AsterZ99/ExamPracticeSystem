import time
import platform

import psutil
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user_id
from app.models.user import User
from app.models.question_bank import QuestionBank
from app.models.question import Question
from app.models.exam import Exam
from app.models.attempt import Attempt

router = APIRouter(prefix="/about", tags=["about"])

_process_start_time = time.time()


@router.get("")
def get_about(db: Session = Depends(get_db), _user_id: int = Depends(get_current_user_id)):
    cpu_percent = psutil.cpu_percent(interval=0.3)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")

    return {
        "system": {
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "hostname": platform.node(),
            "uptime_seconds": int(time.time() - _process_start_time),
            "cpu": {
                "percent": cpu_percent,
                "cores": psutil.cpu_count(logical=True),
                "physical_cores": psutil.cpu_count(logical=False),
            },
            "memory": {
                "total": mem.total,
                "available": mem.available,
                "percent": mem.percent,
                "used": mem.used,
            },
            "disk": {
                "total": disk.total,
                "free": disk.free,
                "percent": disk.percent,
                "used": disk.used,
            },
        },
        "stats": {
            "users": db.query(User).count(),
            "question_banks": db.query(QuestionBank).count(),
            "questions": db.query(Question).count(),
            "exams": db.query(Exam).count(),
            "attempts": db.query(Attempt).count(),
        },
        "tech_stack": {
            "backend": {
                "language": "Python",
                "version": platform.python_version(),
                "framework": "FastAPI",
                "orm": "SQLAlchemy",
                "auth": "JWT + bcrypt",
            },
            "frontend": {
                "language": "TypeScript",
                "framework": "Vue 3",
                "ui": "Element Plus",
                "state": "Pinia",
                "build": "Vite",
            },
            "infra": {
                "database": "PostgreSQL 16",
                "server": "Uvicorn",
                "proxy": "Nginx",
                "container": "Docker Compose",
                "package_backend": "uv",
                "package_frontend": "pnpm",
            },
        },
    }
