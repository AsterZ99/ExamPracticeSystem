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
    # 数据库是否已被改动（restore_backup 开始执行）。在此之前失败 = 库完全没动，
    # 必须退出维护并清除标记，否则全站 503 且重启被标记拦住。
    touched = False

    # 落盘标记：进程若在 DROP SCHEMA 之后被杀，启动时必须能发现“库处于半恢复状态”，
    # 而不是把它当作空库迁移到 head 并继续对外服务。
    db_backup.begin_restore_marker(
        {
            "backup_id": backup_id,
            "operator": task.get("operator"),
            "started_at": time.time(),
        }
    )

    def _mark_touched() -> None:
        nonlocal touched
        touched = True

    def step(phase: str, progress: int, message: str) -> None:
        _update(task, phase=phase, progress=progress, message=message)

    try:
        # 顺序很重要：先进入维护模式压住新写入，再做 pre-restore 快照，否则
        # “快照之后、维护开启之前”的写入会随恢复一起丢失。
        step("enter_maintenance", 5, "进入维护模式并断开连接池")
        set_maintenance(True, "数据库恢复中")
        engine.dispose()

        step("pre_restore_backup", 10, "备份当前数据库")
        current = db_backup.current_revision()
        pre_restore = db_backup.create_backup(
            "pre-restore",
            from_revision=current,
            to_revision=head,
            # 保护待恢复的目标备份：否则 pre-restore 一生成就可能把它挤出保留窗口。
            protect_ids=[backup_id.strip()],
        )
        _update(task, pre_restore_backup=pre_restore["id"])

        step("restoring", 25, "恢复备份数据")
        db_backup.restore_backup(backup_id, on_touch=_mark_touched)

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
        db_backup.clear_restore_marker()
        step("done", 100, "恢复完成")
        _update(task, status="succeeded", finished_at=time.time())
        logger.info(
            "数据库恢复成功 backup=%s from=%s operator=%s",
            backup_id, restored, task.get("operator"),
        )
    except Exception as exc:  # noqa: BLE001 - every failure must be reported
        logger.exception("数据库恢复失败 backup=%s", backup_id)
        if not touched:
            # pre-restore 备份（或更早的步骤）失败：数据库一行都没改。退出维护、
            # 清除标记，并明确告诉管理员“未改动数据库”，避免误导排查。
            set_maintenance(False)
            engine.dispose()
            db_backup.clear_restore_marker()
            _update(
                task,
                status="failed",
                phase="failed",
                progress=100,
                message="恢复未开始：未改动数据库",
                error=str(exc),
                finished_at=time.time(),
            )
            logger.warning("备份阶段失败，数据库未改动，已退出维护模式")
            return
        rolled_back = False
        if pre_restore is not None:
            try:
                step("rollback", 60, "恢复失败，正在回退到恢复前备份")
                engine.dispose()
                db_backup.restore_backup(pre_restore["id"])
                command.upgrade(_alembic_config(), "head")
                engine.dispose()
                set_maintenance(False)
                db_backup.clear_restore_marker()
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