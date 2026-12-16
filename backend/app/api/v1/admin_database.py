"""Q147: admin database maintenance API (status / backups / restore).

Every endpoint requires an administrator.  A restore is destructive, so it is
guarded by an explicit confirm word, refuses to start while another restore
runs, and reports real phase progress through a task record.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.core.maintenance import state as maintenance_state
from app.core.security import require_admin
from app.models.user import User
from app.services import db_backup, db_restore

router = APIRouter(prefix="/admin/database", tags=["admin-database"])

#: The operator must type this exact word; a stray click cannot destroy data.
RESTORE_CONFIRM_WORD = "恢复"


class RestoreRequest(BaseModel):
    backup_id: str = Field(..., min_length=1, max_length=255)
    confirm: str = Field(..., min_length=1, max_length=32)


@router.get("/status")
def database_status(_: User = Depends(require_admin)) -> dict:
    current = db_backup.current_revision()
    head = db_backup.head_revision()
    backups = db_backup.list_backups()
    active = db_restore.active_task()
    return {
        "initialized": current is not None,
        "current_revision": current,
        "head_revision": head,
        "needs_upgrade": current is not None and current != head,
        "maintenance": maintenance_state(),
        "backup_dir": str(db_backup.backup_dir()),
        "backup_count": len(backups),
        "restore_running": active is not None,
    }


@router.get("/backups")
def list_backups(_: User = Depends(require_admin)) -> dict:
    return {"backups": db_backup.list_backups()}


@router.get("/restore")
def list_restore_tasks(_: User = Depends(require_admin)) -> dict:
    return {"tasks": db_restore.list_tasks()}


@router.post("/restore", status_code=status.HTTP_202_ACCEPTED)
def restore_database(
    body: RestoreRequest,
    admin: User = Depends(require_admin),
) -> dict:
    if body.confirm.strip() != RESTORE_CONFIRM_WORD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "RESTORE_CONFIRM_REQUIRED",
                "message": f"危险操作：需输入确认词「{RESTORE_CONFIRM_WORD}」后才能恢复数据库",
            },
        )
    try:
        db_backup.resolve_backup(body.backup_id)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "BACKUP_NOT_FOUND", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "BACKUP_INVALID", "message": str(exc)},
        ) from exc

    try:
        return db_restore.start_restore(body.backup_id, operator=admin.username)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "RESTORE_IN_PROGRESS", "message": str(exc)},
        ) from exc


@router.get("/restore/{task_id}")
def restore_task(task_id: str, _: User = Depends(require_admin)) -> dict:
    task = db_restore.get_task(task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "RESTORE_TASK_NOT_FOUND", "message": "恢复任务不存在或已过期"},
        )
    return task