"""Q147: database backup / restore primitives.

Both the startup auto-backup (before an alembic upgrade) and the admin
page-triggered restore use this module, so the file naming, integrity check,
retention and path-safety rules cannot drift between the two callers.

Backups are plain-SQL ``pg_dump --clean --if-exists`` dumps: they can be
replayed with the mirrored ``psql`` and, unlike ``-Fc``, remain inspectable
with a text editor.  ``postgresql-client-16`` (matching the PostgreSQL 16
server; a 17 client writes PG17-only settings that a 16 server rejects) is
baked into the backend image by ``backend/Dockerfile``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Callable, Iterable
from typing import Any

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from app.core.config import settings

logger = logging.getLogger(__name__)

#: The last line ``pg_dump`` writes in a plain-SQL dump.  A truncated or
#: half-written file lacks it, which is how a broken backup is detected before
#: anyone relies on it.
DUMP_MARKER = "PostgreSQL database dump complete"

#: Never start a backup with less than this much free space, even for a tiny
#: database (the dump needs room for the dump plus the existing WAL churn).
MIN_FREE_BYTES = 256 * 1024 * 1024

#: The dump/restore binaries must match the PostgreSQL 16 server.  A 17
#: ``pg_dump`` writes ``SET transaction_timeout`` (a PG17-only GUC) which a 16
#: server rejects on replay, breaking both restore and rollback.
CLIENT_MAJOR = 16

#: Presence of this file means a restore was interrupted (crash/kill): the
#: startup path must not treat the half-restored database as an empty one.
RESTORE_MARKER = ".restore-in-progress.json"


def _backend_dir() -> Path:
    return Path(__file__).resolve().parents[2]


def _alembic_config() -> Config:
    return Config(str(_backend_dir() / "alembic.ini"))


def backup_dir() -> Path:
    directory = Path(settings.DB_BACKUP_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:  # pragma: no cover - non-POSIX or restricted mount
        pass
    return directory


def _ensure_client_version(binary: str) -> None:
    """Refuse to dump/restore with a client whose major differs from the server."""

    try:
        result = subprocess.run(
            [binary, "--version"], check=True, capture_output=True, text=True
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"找不到 {binary}：backend 镜像缺少 postgresql-client（Q147）") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"无法读取 {binary} 版本：{(exc.stderr or '').strip()[-200:]}") from exc
    text = (result.stdout or "").strip()
    match = re.search(r"(\d+)\.", text)
    if not match:
        raise RuntimeError(f"无法解析 {binary} 版本：{text!r}")
    major = int(match.group(1))
    if major != CLIENT_MAJOR:
        raise RuntimeError(
            f"{binary} 主版本为 {major}，必须为 {CLIENT_MAJOR}"
            f"（与 PostgreSQL {CLIENT_MAJOR} 服务端一致，否则 dump 回放会失败）"
        )


def begin_restore_marker(payload: dict[str, Any]) -> None:
    path = backup_dir() / RESTORE_MARKER
    # fsync：宿主机断电时标记必须落盘，否则重启会把半恢复的库当空库迁移。
    with path.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2))
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.chmod(path, 0o600)
    except OSError:  # pragma: no cover
        pass


def clear_restore_marker() -> None:
    try:
        (backup_dir() / RESTORE_MARKER).unlink(missing_ok=True)
    except OSError:  # pragma: no cover
        pass


def restore_in_progress() -> dict[str, Any] | None:
    """Return the on-disk restore marker, if a restore was interrupted."""

    try:
        path = backup_dir() / RESTORE_MARKER
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        # 备份目录不可读/不可创建（如只读环境或测试环境）时视为无标记：
        # 这个函数是只读探测，不应因为目录缺失让启动或 worker 崩溃。
        return None
    except json.JSONDecodeError:
        return {"unreadable": True}


def head_revision() -> str | None:
    return ScriptDirectory.from_config(_alembic_config()).get_current_head()


def current_revision() -> str | None:
    """The database's ``alembic_version``; ``None`` for an uninitialised DB.

    A missing ``alembic_version`` table means "brand new database" and returns
    ``None``.  A connection failure is *not* swallowed: the caller must fail
    instead of treating an unreachable database as empty and migrating it.
    """

    engine = create_engine(settings.DATABASE_URL)
    try:
        with engine.connect() as connection:
            row = connection.execute(text("SELECT version_num FROM alembic_version")).first()
            return None if row is None else str(row[0])
    except ProgrammingError:
        return None
    finally:
        engine.dispose()


def database_size_bytes() -> int | None:
    engine = create_engine(settings.DATABASE_URL)
    try:
        with engine.connect() as connection:
            value = connection.execute(text("SELECT pg_database_size(current_database())")).scalar()
            return int(value) if value is not None else None
    except Exception:  # pragma: no cover - size is advisory only
        return None
    finally:
        engine.dispose()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _has_dump_marker(path: Path) -> bool:
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            handle.seek(max(0, size - 8192))
            tail = handle.read().decode("utf-8", errors="ignore")
        return DUMP_MARKER in tail
    except OSError:
        return False


def _sidecar(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".json")


def create_backup(
    reason: str,
    *,
    from_revision: str | None = None,
    to_revision: str | None = None,
    protect_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Write a verified plain-SQL backup into ``DB_BACKUP_DIR``.

    Raises on any failure (missing binary, pg_dump error, empty/incomplete
    file, insufficient disk space) because the startup path must refuse to
    migrate without a usable backup.
    """

    _ensure_client_version("pg_dump")
    directory = backup_dir()
    database_size = database_size_bytes()
    free = shutil.disk_usage(directory).free
    needed = max(MIN_FREE_BYTES, int((database_size or 0) * 1.2) + 64 * 1024 * 1024)
    if free < needed:
        raise RuntimeError(
            f"备份空间不足：需要约 {needed} 字节，可用 {free} 字节（目录 {directory}）"
        )

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    if reason == "pre-migration":
        name = f"pre-migration-{from_revision or 'unknown'}-to-{to_revision or 'head'}-{timestamp}.sql"
    else:
        name = f"{reason}-{timestamp}.sql"
    final_path = directory / name
    temp_path = directory / f".{name}.tmp"

    command = [
        "pg_dump",
        "--clean",
        "--if-exists",
        "--no-owner",
        "--no-privileges",
        "-f",
        str(temp_path),
        settings.DATABASE_URL,
    ]
    logger.info("开始数据库备份 reason=%s target=%s", reason, name)
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        temp_path.unlink(missing_ok=True)
        raise RuntimeError("找不到 pg_dump：backend 镜像缺少 postgresql-client（Q147）") from exc
    except subprocess.CalledProcessError as exc:
        temp_path.unlink(missing_ok=True)
        detail = (exc.stderr or "").strip()[-500:]
        raise RuntimeError(f"pg_dump 失败：{detail or exc.returncode}") from exc

    try:
        if not temp_path.exists() or temp_path.stat().st_size == 0:
            raise RuntimeError("备份文件为空")
        if not _has_dump_marker(temp_path):
            raise RuntimeError("备份文件不完整（缺少 pg_dump 完成标记）")
        try:
            os.chmod(temp_path, 0o600)
        except OSError:  # pragma: no cover
            pass
        temp_path.replace(final_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    info: dict[str, Any] = {
        "id": final_path.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "size_bytes": final_path.stat().st_size,
        "reason": reason,
        "from_revision": from_revision,
        "to_revision": to_revision,
        "sha256": _sha256(final_path),
    }
    try:
        _sidecar(final_path).write_text(
            json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        logger.warning("备份元数据写入失败（不影响备份本身）: %s", _sidecar(final_path))
    prune_backups(protect=protect_ids)
    logger.info("数据库备份完成 %s (%d 字节)", final_path.name, info["size_bytes"])
    return info


def list_backups() -> list[dict[str, Any]]:
    directory = backup_dir()
    items: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.sql")):
        if path.name.startswith("."):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        meta: dict[str, Any] = {}
        sidecar = _sidecar(path)
        if sidecar.exists():
            try:
                meta = json.loads(sidecar.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                meta = {}
        items.append(
            {
                "id": path.name,
                "created_at": meta.get("created_at")
                or datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                "size_bytes": stat.st_size,
                "reason": meta.get("reason"),
                "from_revision": meta.get("from_revision"),
                "to_revision": meta.get("to_revision"),
                "sha256": meta.get("sha256"),
                "valid": stat.st_size > 0 and _has_dump_marker(path),
            }
        )
    items.sort(key=lambda item: str(item["created_at"]), reverse=True)
    return items


def find_backup(from_revision: str | None, to_revision: str | None) -> dict[str, Any] | None:
    """Return an existing valid pre-migration backup for the same hop."""

    for item in list_backups():
        if (
            item.get("reason") == "pre-migration"
            and item.get("from_revision") == from_revision
            and item.get("to_revision") == to_revision
            and item.get("valid")
        ):
            return item
    return None


def resolve_backup(backup_id: str) -> Path:
    """Resolve one backup by bare filename, refusing path traversal."""

    name = str(backup_id or "").strip()
    if (
        not name
        or name != os.path.basename(name)
        or not name.endswith(".sql")
        or name.startswith(".")
    ):
        raise ValueError("非法的备份标识")
    directory = backup_dir().resolve()
    path = (directory / name).resolve()
    if directory not in path.parents or not path.is_file():
        raise FileNotFoundError(f"备份不存在：{name}")
    if not _has_dump_marker(path):
        raise ValueError("备份文件不完整（缺少 pg_dump 完成标记），拒绝恢复")
    return path


def prune_backups(keep: int | None = None, protect: Iterable[str] = ()) -> None:
    """Delete backups beyond ``keep``, never touching ``protect`` ids.

    The restore flow must protect the very backup it is about to replay: the
    pre-restore snapshot it creates would otherwise push the selected (oldest)
    backup out of the retention window and the restore would fail with
    ``FileNotFoundError``.
    """

    limit = settings.DB_BACKUP_KEEP if keep is None else keep
    protected = set(protect)
    items = [item for item in list_backups() if str(item["id"]) not in protected]
    for item in items[limit:]:
        path = backup_dir() / str(item["id"])
        try:
            path.unlink()
            _sidecar(path).unlink(missing_ok=True)
            logger.info("清理过期备份 %s", item["id"])
        except OSError:  # pragma: no cover
            logger.warning("清理备份失败 %s", item["id"])


def _reset_public_schema() -> None:
    """Drop every object in ``public`` before replaying a backup.

    A plain ``pg_dump --clean`` dump only drops the objects it contains.  When
    the current database is *newer* than the backup (the normal restore case),
    tables added by later migrations are not in the dump and keep their foreign
    keys pointing at recreated tables, so ``DROP TABLE users`` fails with
    "constraint ... depends on index users_pkey".  Dropping the whole schema
    removes those later tables too; the dump recreates the public schema's
    contents and its ``CREATE EXTENSION vector``.

    Other sessions (worker containers, stale pools) are terminated first,
    otherwise ``DROP SCHEMA`` blocks on their locks.
    """

    engine = create_engine(settings.DATABASE_URL, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND pid <> pg_backend_pid()"
                )
            )
            connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
    finally:
        engine.dispose()


def restore_backup(backup_id: str, *, on_touch: Callable[[], None] | None = None) -> None:
    """Replay a backup over the *current* database (destructive).

    The caller must have entered maintenance mode and disposed the application
    connection pool first, otherwise the ``DROP`` statements in the dump can
    block on live sessions.
    """

    _ensure_client_version("psql")
    path = resolve_backup(backup_id)
    sidecar = _sidecar(path)
    if sidecar.exists():
        try:
            expected = json.loads(sidecar.read_text(encoding="utf-8")).get("sha256")
        except (OSError, json.JSONDecodeError):
            expected = None
        if expected and _sha256(path) != expected:
            raise RuntimeError(f"备份文件校验和不匹配，拒绝恢复：{path.name}")
    # 校验（版本/存在/sha256）全部通过、即将改动数据库时才通知调用方，
    # 否则“校验失败”会被误判成“已改动”而触发不必要的回退重放。
    if on_touch is not None:
        on_touch()
    _reset_public_schema()
    command = [
        "psql",
        settings.DATABASE_URL,
        "-v",
        "ON_ERROR_STOP=1",
        "-f",
        str(path),
    ]
    logger.info("开始恢复数据库备份 %s", path.name)
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise RuntimeError("找不到 psql：backend 镜像缺少 postgresql-client（Q147）") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip()[-500:]
        raise RuntimeError(f"psql 恢复失败：{detail or exc.returncode}") from exc
    logger.info("数据库恢复完成 %s", path.name)