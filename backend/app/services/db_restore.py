"""Q147: admin-triggered database restore orchestration.

A restore runs in a background thread because a real database can take minutes
to replay.  The task record exposes *real* phase progress (the percentages
below track actual steps, not a timer), so the admin page never shows a fake
progress bar.

Recovery semantics (fixed with the operator before implementation):

* the restore replays a backup taken **before** an earlier upgrade (usually a
  lower alembic revision), therefore the schema is upgraded back to ``head``
  right after the replay;
* before touching anything the current database is backed up as
  ``pre-restore-*``; if the restore or the re-upgrade fails, that backup is
  replayed automatically;
* if even the rollback fails the process stays in maintenance mode so no
  business traffic can hit a half-restored database.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config

from app.core.database import engine
from app.core.maintenance import set_maintenance
from app.services import db_backup

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
_TASKS: dict[str, dict[str, Any]] = {}
_ACTIVE_ID: str | None = None
_MAX_KEPT_TASKS = 20


def _alembic_config() -> Config:
    return Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))


def _update(task: dict[str, Any], **fields: Any) -> None:
    with _LOCK:
        task.update(fields)


def _public(task: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        return dict(task)


def active_task() -> dict[str, Any] | None:
    with _LOCK:
        if _ACTIVE_ID is None:
            return None
        return dict(_TASKS[_ACTIVE_ID])


def start_restore(backup_id: str, *, operator: str | None = None) -> dict[str, Any]:
    """Validate and queue one restore; at most one runs at a time."""

    global _ACTIVE_ID
    with _LOCK:
        if _ACTIVE_ID is not None and _TASKS.get(_ACTIVE_ID, {}).get("status") == "running":
            raise RuntimeError("已有数据库恢复任务在运行，请等待其结束")
        task_id = uuid.uuid4().hex
        task: dict[str, Any] = {
            "id": task_id,
            "status": "running",
            "phase": "queued",
            "progress": 0,
            "message": "任务已排队",
            "error": None,
            "backup_id": backup_id,
            "pre_restore_backup": None,
            "operator": operator,
            "started_at": time.time(),
            "finished_at": None,
        }
        _TASKS[task_id] = task
        _ACTIVE_ID = task_id
        # Drop the oldest finished tasks so the map stays bounded.
        if len(_TASKS) > _MAX_KEPT_TASKS:
            finished = [
                key for key, value in sorted(_TASKS.items(), key=lambda kv: kv[1]["started_at"])
                if value.get("status") != "running"
            ]
            for key in finished[: len(_TASKS) - _MAX_KEPT_TASKS]:
                _TASKS.pop(key, None)
    threading.Thread(target=_run, args=(task_id, backup_id), daemon=True, name="db-restore").start()
    return _public(task)


def get_task(task_id: str) -> dict[str, Any] | None:
    with _LOCK:
        task = _TASKS.get(task_id)
        return dict(task) if task else None


def list_tasks(limit: int = 20) -> list[dict[str, Any]]:
    with _LOCK:
        tasks = sorted(_TASKS.values(), key=lambda item: item["started_at"], reverse=True)
        return [dict(task) for task in tasks[:limit]]


def _run(task_id: str, backup_id: str) -> None:
    global _ACTIVE_ID
    with _LOCK:
        task = _TASKS[task_id]
    head = db_backup.head_revision()
    pre_restore: dict[str, Any] | None = None

    def step(phase: str, progress: int, message: str) -> None:
        _update(task, phase=phase, progress=progress, message=message)

    try:
        step("pre_restore_backup", 5, "备份当前数据库")
        current = db_backup.current_revision()
        pre_restore = db_backup.create_backup(
            "pre-restore", from_revision=current, to_revision=head
        )
        _update(task, pre_restore_backup=pre_restore["id"])

        step("enter_maintenance", 15, "进入维护模式并断开连接池")
        set_maintenance(True, "数据库恢复中")
        engine.dispose()

        step("restoring", 25, "恢复备份数据")
        db_backup.restore_backup(backup_id)

        step("verify_schema", 60, "校验恢复后的数据库")
        engine.dispose()
        restored = db_backup.current_revision()

        step("upgrade_head", 70, "升级到当前版本")
        command.upgrade(_alembic_config(), "head")
        engine.dispose()

        step("verify_head", 90, "校验最终版本")
        final = db_backup.current_revision()
        if final != head:
            raise RuntimeError(f"恢复并升级后版本为 {final}，未达到 head {head}")

        set_maintenance(False)
        step("done", 100, "恢复完成")
        _update(task, status="succeeded", finished_at=time.time())
        logger.info(
            "数据库恢复成功 backup=%s from=%s operator=%s",
            backup_id, restored, task.get("operator"),
        )
    except Exception as exc:  # noqa: BLE001 - every failure must be reported
        logger.exception("数据库恢复失败 backup=%s", backup_id)
        rolled_back = False
        if pre_restore is not None:
            try:
                step("rollback", 60, "恢复失败，正在回退到恢复前备份")
                engine.dispose()
                db_backup.restore_backup(pre_restore["id"])
                command.upgrade(_alembic_config(), "head")
                engine.dispose()
                set_maintenance(False)
                rolled_back = True
                logger.warning("恢复失败，已回退到 %s", pre_restore["id"])
            except Exception:  # noqa: BLE001
                logger.exception("回退到恢复前备份也失败，保持维护模式")
                engine.dispose()
        _update(
            task,
            status="failed",
            phase="failed",
            progress=100,
            message=(
                "恢复失败，已回退到恢复前备份"
                if rolled_back
                else "恢复失败且回退失败：服务保持维护模式，请人工处理"
            ),
            error=str(exc),
            finished_at=time.time(),
        )
    finally:
        with _LOCK:
            _ACTIVE_ID = None