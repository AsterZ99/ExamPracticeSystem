"""Q147: startup auto-backup + admin restore contracts.

These tests use mocks for ``pg_dump``/``psql``/alembic so they run without a
PostgreSQL server or the client binaries; the real binaries are exercised by
the isolated-database integration lane.
"""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app.api.v1.admin_database import RestoreRequest, restore_database
from app.core import maintenance
from app.core.config import settings
from app.services import db_backup, db_restore

MARKER = db_backup.DUMP_MARKER


def _fake_dump(cmd, check, capture_output, text):
    target = Path(cmd[cmd.index("-f") + 1])
    target.write_text(f"-- fake dump\n{MARKER}\n", encoding="utf-8")
    return subprocess.CompletedProcess(cmd, 0, "", "")


class _BackupBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._originals = {
            "DB_BACKUP_DIR": settings.DB_BACKUP_DIR,
            "DB_BACKUP_KEEP": settings.DB_BACKUP_KEEP,
        }
        settings.DB_BACKUP_DIR = self._tmp.name
        settings.DB_BACKUP_KEEP = 3
        # 测试环境没有 pg_dump/psql，版本校验由镜像构建保证；这里统一屏蔽。
        self._version_patch = patch.object(db_backup, "_ensure_client_version")
        self._version_patch.start()
        self.addCleanup(self._version_patch.stop)

    def tearDown(self) -> None:
        for key, value in self._originals.items():
            setattr(settings, key, value)
        self._tmp.cleanup()


class MaintenanceModeTests(unittest.TestCase):
    def tearDown(self) -> None:
        maintenance.set_maintenance(False)

    def test_allows_only_operator_paths(self) -> None:
        allowed = [
            "/api/v1/users/login",
            "/api/v1/admin/database/status",
            "/api/v1/admin/database/restore",
            "/api/v1/about/health/logs",
            "/health",
        ]
        blocked = ["/api/v1/questions", "/api/v1/exams/start", "/api/mcp", "/api/v1/users/1/profile"]
        for path in allowed:
            with self.subTest(path=path):
                self.assertTrue(maintenance.is_allowed_path(path))
        for path in blocked:
            with self.subTest(path=path):
                self.assertFalse(maintenance.is_allowed_path(path))

    def test_state_toggles(self) -> None:
        self.assertFalse(maintenance.is_maintenance())
        maintenance.set_maintenance(True, "数据库恢复中")
        self.assertTrue(maintenance.is_maintenance())
        self.assertEqual(maintenance.state()["reason"], "数据库恢复中")
        maintenance.set_maintenance(False)
        self.assertFalse(maintenance.is_maintenance())
        self.assertIsNone(maintenance.state()["started_at"])


class BackupPrimitiveTests(_BackupBase):
    def test_create_backup_writes_verified_file_and_sidecar(self) -> None:
        with patch.object(db_backup.subprocess, "run", side_effect=_fake_dump), \
             patch.object(db_backup, "database_size_bytes", return_value=1024):
            info = db_backup.create_backup("pre-migration", from_revision="014", to_revision="044")
        path = Path(self._tmp.name) / info["id"]
        self.assertTrue(path.is_file())
        self.assertIn(MARKER, path.read_text(encoding="utf-8"))
        self.assertEqual(info["from_revision"], "014")
        self.assertEqual(info["to_revision"], "044")
        self.assertEqual(info["reason"], "pre-migration")
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
        self.assertTrue((Path(self._tmp.name) / (info["id"] + ".json")).is_file())

    def test_missing_marker_is_rejected_and_leaves_nothing(self) -> None:
        def fake_broken(cmd, check, capture_output, text):
            target = Path(cmd[cmd.index("-f") + 1])
            target.write_text("-- truncated dump\n", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with patch.object(db_backup.subprocess, "run", side_effect=fake_broken), \
             patch.object(db_backup, "database_size_bytes", return_value=0):
            with self.assertRaises(RuntimeError):
                db_backup.create_backup("pre-migration")
        leftovers = [p.name for p in Path(self._tmp.name).iterdir()]
        self.assertEqual(leftovers, [], f"不完整备份必须清理干净: {leftovers}")

    def test_pg_dump_failure_raises(self) -> None:
        error = subprocess.CalledProcessError(1, ["pg_dump"], stderr="boom")
        with patch.object(db_backup.subprocess, "run", side_effect=error), \
             patch.object(db_backup, "database_size_bytes", return_value=0):
            with self.assertRaises(RuntimeError) as ctx:
                db_backup.create_backup("pre-restore")
        self.assertIn("pg_dump", str(ctx.exception))

    def test_insufficient_disk_space_is_refused(self) -> None:
        with patch.object(db_backup, "database_size_bytes", return_value=10**12), \
             patch.object(db_backup.shutil, "disk_usage") as disk:
            disk.return_value = type("U", (), {"free": 1024})()
            with self.assertRaises(RuntimeError) as ctx:
                db_backup.create_backup("pre-migration")
        self.assertIn("空间不足", str(ctx.exception))

    def test_list_marks_invalid_and_sorts_desc(self) -> None:
        good = Path(self._tmp.name) / "pre-migration-014-to-044-20260101-000000.sql"
        good.write_text(f"-- d\n{MARKER}\n", encoding="utf-8")
        (Path(self._tmp.name) / (good.name + ".json")).write_text(
            '{"created_at": "2030-01-01T00:00:00+00:00", "reason": "pre-migration"}',
            encoding="utf-8",
        )
        bad = Path(self._tmp.name) / "pre-restore-20250101-000000.sql"
        bad.write_text("-- truncated\n", encoding="utf-8")
        items = {item["id"]: item for item in db_backup.list_backups()}
        self.assertTrue(items[good.name]["valid"])
        self.assertFalse(items[bad.name]["valid"])
        self.assertEqual(db_backup.list_backups()[0]["id"], good.name)

    def test_resolve_backup_refuses_traversal(self) -> None:
        for bad_id in ("../etc/passwd", "a/b.sql", ".hidden.sql", "", "x.txt"):
            with self.subTest(bad_id=bad_id):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    db_backup.resolve_backup(bad_id)

    def test_prune_keeps_the_newest(self) -> None:
        with patch.object(db_backup.subprocess, "run", side_effect=_fake_dump), \
             patch.object(db_backup, "database_size_bytes", return_value=0):
            for index in range(4):
                db_backup.create_backup(f"pre-restore-{index}")
        remaining = db_backup.list_backups()
        self.assertEqual(len(remaining), settings.DB_BACKUP_KEEP)


class RestoreResetTests(_BackupBase):
    """恢复前必须先清空 public schema，否则新版本新增表会阻塞旧版 DROP。"""

    def test_restore_resets_schema_and_terminates_sessions(self) -> None:
        path = Path(self._tmp.name) / "pre-migration-014-to-044-x.sql"
        path.write_text(f"-- d\n{MARKER}\n", encoding="utf-8")
        statements: list[str] = []

        class _Connection:
            def execute(self, statement):
                statements.append(str(statement))

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        class _Engine:
            def connect(self):
                return _Connection()

            def dispose(self):
                return None

        with patch.object(db_backup, "create_engine", return_value=_Engine()), \
             patch.object(db_backup.subprocess, "run") as run:
            db_backup.restore_backup(path.name)
        joined = " ".join(statements)
        self.assertIn("pg_terminate_backend", joined)
        self.assertIn("DROP SCHEMA IF EXISTS public CASCADE", joined)
        self.assertIn("CREATE SCHEMA public", joined)
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertEqual(command[0], "psql")

    def test_restore_uses_reset_then_dump_in_order(self) -> None:
        path = Path(self._tmp.name) / "pre-restore-x.sql"
        path.write_text(f"-- d\n{MARKER}\n", encoding="utf-8")
        events: list[str] = []

        class _Connection:
            def execute(self, statement):
                events.append("reset:" + str(statement)[:20])

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        class _Engine:
            def connect(self):
                return _Connection()

            def dispose(self):
                return None

        with patch.object(db_backup, "create_engine", return_value=_Engine()), \
             patch.object(db_backup.subprocess, "run", side_effect=lambda *a, **k: events.append("psql")):
            db_backup.restore_backup(path.name)
        self.assertTrue(events[0].startswith("reset:"))
        self.assertEqual(events[-1], "psql")


class PruneProtectTests(_BackupBase):
    """P1-1：保留清理绝不能删掉正要恢复的目标备份。"""

    def _write(self, name: str, created: str) -> str:
        import json
        path = Path(self._tmp.name) / name
        path.write_text(f"-- d\n{MARKER}\n", encoding="utf-8")
        (Path(self._tmp.name) / (name + ".json")).write_text(
            json.dumps({"created_at": created, "reason": "pre-migration"}), encoding="utf-8"
        )
        return name

    def test_prune_protects_restore_target(self) -> None:
        names = [
            self._write(f"pre-migration-014-to-044-2026010{i}-000000-000000.sql",
                        f"2026-01-0{i + 1}T00:00:00+00:00")
            for i in range(4)
        ]
        # 最旧的一份是待恢复目标：keep=1 时它必须被保护。
        db_backup.prune_backups(keep=1, protect=[names[0]])
        remaining = {item["id"] for item in db_backup.list_backups()}
        self.assertIn(names[0], remaining, "恢复目标被保留清理误删（P1-1）")
        self.assertIn(names[-1], remaining)


class RestoreMarkerTests(_BackupBase):
    """P1-2：恢复中断的落盘标记必须让启动 fail-stop。"""

    def test_marker_roundtrip_and_startup_refuses(self) -> None:
        db_backup.begin_restore_marker({"backup_id": "x", "operator": "admin"})
        self.assertIsNotNone(db_backup.restore_in_progress())
        from app.main import _prepare_database_on_startup
        with patch.object(db_backup, "restore_in_progress", return_value={"backup_id": "x"}):
            with self.assertRaises(RuntimeError) as ctx:
                _prepare_database_on_startup()
        self.assertIn("恢复标记", str(ctx.exception))
        db_backup.clear_restore_marker()
        self.assertIsNone(db_backup.restore_in_progress())


class RestoreValidationTests(_BackupBase):
    """校验（sha256）失败不得触发 on_touch、也不得重置 schema。"""

    def test_sha256_mismatch_does_not_touch_or_reset(self) -> None:
        import json
        path = Path(self._tmp.name) / "pre-migration-014-to-044-x.sql"
        path.write_text(f"-- d\n{MARKER}\n", encoding="utf-8")
        (Path(self._tmp.name) / (path.name + ".json")).write_text(
            json.dumps({"sha256": "deadbeef"}), encoding="utf-8"
        )
        touched: list[int] = []
        with patch.object(db_backup, "create_engine") as engine, \
             patch.object(db_backup.subprocess, "run") as run:
            with self.assertRaises(RuntimeError):
                db_backup.restore_backup(path.name, on_touch=lambda: touched.append(1))
        self.assertEqual(touched, [], "sha256 校验失败不能触发 on_touch")
        engine.assert_not_called()
        run.assert_not_called()

    def test_touch_fires_only_after_validation_passes(self) -> None:
        path = Path(self._tmp.name) / "pre-restore-y.sql"
        path.write_text(f"-- d\n{MARKER}\n", encoding="utf-8")
        # 无 sidecar → 跳过 sha256；校验通过后 on_touch 必须在 reset 之前触发。
        events: list[str] = []
        with patch.object(db_backup, "create_engine", return_value=_NullEngine()), \
             patch.object(db_backup.subprocess, "run", side_effect=lambda *a, **k: events.append("psql")):
            db_backup.restore_backup(path.name, on_touch=lambda: events.append("touch"))
        self.assertEqual(events[0], "touch")
        self.assertEqual(events[-1], "psql")


class _NullEngine:
    def connect(self):
        class _Conn:
            def execute(self, _statement):
                return None

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return _Conn()

    def dispose(self):
        return None


class StartupMigrationTests(_BackupBase):
    def _run(self):
        from app.main import _prepare_database_on_startup
        with patch.object(db_backup, "restore_in_progress", return_value=None):
            return _prepare_database_on_startup()

    def test_sqlite_is_skipped(self) -> None:
        with patch.object(settings, "DATABASE_URL", "sqlite:///:memory:"), \
             patch.object(db_backup, "current_revision") as current:
            self._run()
        current.assert_not_called()

    def test_fresh_database_initialises_without_backup(self) -> None:
        with patch.object(settings, "DATABASE_URL", "postgresql://u:p@h/db"), \
             patch.object(db_backup, "current_revision", return_value=None), \
             patch.object(db_backup, "head_revision", return_value="044"), \
             patch.object(db_backup, "create_backup") as backup, \
             patch("app.main.command.upgrade") as upgrade:
            self._run()
        backup.assert_not_called()
        upgrade.assert_called_once()

    def test_up_to_date_database_does_not_migrate(self) -> None:
        with patch.object(settings, "DATABASE_URL", "postgresql://u:p@h/db"), \
             patch.object(db_backup, "current_revision", return_value="044"), \
             patch.object(db_backup, "head_revision", return_value="044"), \
             patch.object(db_backup, "create_backup") as backup, \
             patch("app.main.command.upgrade") as upgrade:
            self._run()
        backup.assert_not_called()
        upgrade.assert_not_called()

    def test_outdated_database_backs_up_before_migrating(self) -> None:
        order: list[str] = []
        with patch.object(settings, "DATABASE_URL", "postgresql://u:p@h/db"), \
             patch.object(settings, "AUTO_BACKUP_BEFORE_MIGRATION", True), \
             patch.object(db_backup, "current_revision", return_value="014"), \
             patch.object(db_backup, "head_revision", return_value="044"), \
             patch.object(db_backup, "create_backup",
                          side_effect=lambda *a, **k: order.append("backup") or {"id": "x", "size_bytes": 1}), \
             patch("app.main.command.upgrade", side_effect=lambda *a: order.append("upgrade")):
            self._run()
        self.assertEqual(order, ["backup", "upgrade"], "必须先生成备份再迁移")

    def test_reuse_disabled_always_creates_fresh_backup(self) -> None:
        with patch.object(settings, "DATABASE_URL", "postgresql://u:p@h/db"), \
             patch.object(settings, "AUTO_BACKUP_BEFORE_MIGRATION", True), \
             patch.object(settings, "AUTO_BACKUP_REUSE", False), \
             patch.object(db_backup, "current_revision", return_value="014"), \
             patch.object(db_backup, "head_revision", return_value="044"), \
             patch.object(db_backup, "find_backup") as find, \
             patch.object(db_backup, "create_backup", return_value={"id": "x", "size_bytes": 1}) as create, \
             patch("app.main.command.upgrade"):
            self._run()
        find.assert_not_called()
        create.assert_called_once()

    def test_reuse_enabled_consults_existing_backup(self) -> None:
        with patch.object(settings, "DATABASE_URL", "postgresql://u:p@h/db"), \
             patch.object(settings, "AUTO_BACKUP_BEFORE_MIGRATION", True), \
             patch.object(settings, "AUTO_BACKUP_REUSE", True), \
             patch.object(db_backup, "current_revision", return_value="014"), \
             patch.object(db_backup, "head_revision", return_value="044"), \
             patch.object(db_backup, "find_backup", return_value={"id": "old"}) as find, \
             patch.object(db_backup, "create_backup") as create, \
             patch("app.main.command.upgrade"):
            self._run()
        find.assert_called_once_with("014", "044")
        create.assert_not_called()

    def test_backup_failure_is_fail_stop(self) -> None:
        with patch.object(settings, "DATABASE_URL", "postgresql://u:p@h/db"), \
             patch.object(settings, "AUTO_BACKUP_BEFORE_MIGRATION", True), \
             patch.object(db_backup, "current_revision", return_value="014"), \
             patch.object(db_backup, "head_revision", return_value="044"), \
             patch.object(db_backup, "create_backup", side_effect=RuntimeError("no space")), \
             patch("app.main.command.upgrade") as upgrade:
            with self.assertRaises(RuntimeError):
                self._run()
        upgrade.assert_not_called()


class AdminRestoreApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.admin = type("A", (), {"username": "admin"})()
        self.task = {"id": "t1", "status": "running", "progress": 0}

    def _call(self, body: RestoreRequest):
        return restore_database(body, admin=self.admin)

    def test_wrong_confirm_word_is_refused(self) -> None:
        from fastapi import HTTPException
        with patch.object(db_backup, "resolve_backup"):
            with self.assertRaises(HTTPException) as ctx:
                self._call(RestoreRequest(backup_id="a.sql", confirm="确定"))
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail["code"], "RESTORE_CONFIRM_REQUIRED")

    def test_missing_backup_is_404(self) -> None:
        from fastapi import HTTPException
        with patch.object(db_backup, "resolve_backup", side_effect=FileNotFoundError("nope")):
            with self.assertRaises(HTTPException) as ctx:
                self._call(RestoreRequest(backup_id="a.sql", confirm="恢复"))
        self.assertEqual(ctx.exception.status_code, 404)

    def test_concurrent_restore_is_409(self) -> None:
        from fastapi import HTTPException
        with patch.object(db_backup, "resolve_backup"), \
             patch.object(db_restore, "start_restore", side_effect=RuntimeError("busy")):
            with self.assertRaises(HTTPException) as ctx:
                self._call(RestoreRequest(backup_id="a.sql", confirm="恢复"))
        self.assertEqual(ctx.exception.status_code, 409)

    def test_valid_restore_returns_task(self) -> None:
        with patch.object(db_backup, "resolve_backup"), \
             patch.object(db_restore, "start_restore", return_value=self.task) as start:
            result = self._call(RestoreRequest(backup_id="a.sql", confirm="恢复"))
        self.assertEqual(result["id"], "t1")
        start.assert_called_once_with("a.sql", operator="admin")


class RestoreTaskTests(unittest.TestCase):
    def _run_task(self, *, restore_side_effect=None, final_revision="044"):
        db_restore._TASKS.clear()
        db_restore._ACTIVE_ID = None
        task_id = "unit-task"
        db_restore._TASKS[task_id] = {
            "id": task_id, "status": "running", "phase": "queued", "progress": 0,
            "message": "", "error": None, "backup_id": "pre-migration-014-to-044-x.sql",
            "pre_restore_backup": None, "operator": "admin",
            "started_at": datetime.now(timezone.utc).timestamp(), "finished_at": None,
        }
        revisions = ["014", "014", final_revision]
        maintenance_calls: list[bool] = []
        with patch.object(db_backup, "head_revision", return_value="044"), \
             patch.object(db_backup, "current_revision",
                          side_effect=lambda: revisions.pop(0) if revisions else final_revision), \
             patch.object(db_backup, "create_backup",
                          return_value={"id": "pre-restore-x.sql", "size_bytes": 1}), \
             patch.object(db_backup, "restore_backup", side_effect=restore_side_effect), \
             patch.object(db_restore, "engine"), \
             patch.object(db_restore.command, "upgrade"), \
             patch.object(db_restore, "set_maintenance",
                          side_effect=lambda active, *a: maintenance_calls.append(active)), \
             patch.object(db_backup, "begin_restore_marker"), \
             patch.object(db_backup, "clear_restore_marker"):
            db_restore._run(task_id, "pre-migration-014-to-044-x.sql")
        return db_restore.get_task(task_id), maintenance_calls

    def test_successful_restore_reaches_head_and_leaves_maintenance(self) -> None:
        task, calls = self._run_task()
        self.assertEqual(task["status"], "succeeded")
        self.assertEqual(task["progress"], 100)
        self.assertEqual(calls, [True, False], "恢复期间进维护、成功后退出维护")

    def test_pre_restore_backup_failure_leaves_service_usable(self) -> None:
        """复审 P1：pre-restore 备份失败时库未动，必须退出维护并清标记。"""
        db_restore._TASKS.clear()
        db_restore._ACTIVE_ID = None
        task_id = "backup-fail"
        db_restore._TASKS[task_id] = {
            "id": task_id, "status": "running", "phase": "queued", "progress": 0,
            "message": "", "error": None, "backup_id": "x.sql",
            "pre_restore_backup": None, "operator": "admin",
            "started_at": datetime.now(timezone.utc).timestamp(), "finished_at": None,
        }
        maintenance_calls: list[bool] = []
        with patch.object(db_backup, "head_revision", return_value="044"), \
             patch.object(db_backup, "current_revision", return_value="044"), \
             patch.object(db_backup, "create_backup", side_effect=RuntimeError("no space")), \
             patch.object(db_backup, "restore_backup") as restore, \
             patch.object(db_restore, "engine"), \
             patch.object(db_restore.command, "upgrade"), \
             patch.object(db_restore, "set_maintenance",
                          side_effect=lambda active, *a: maintenance_calls.append(active)), \
             patch.object(db_backup, "begin_restore_marker"), \
             patch.object(db_backup, "clear_restore_marker") as clear_marker:
            db_restore._run(task_id, "x.sql")
        task = db_restore.get_task(task_id)
        self.assertEqual(task["status"], "failed")
        self.assertIn("未改动数据库", task["message"])
        self.assertEqual(maintenance_calls, [True, False], "备份失败后必须退出维护模式")
        clear_marker.assert_called_once()
        restore.assert_not_called()

    def test_failed_restore_rolls_back_to_pre_restore(self) -> None:
        calls: list[str] = []

        def flaky(backup_id, **kwargs):
            # 真实 restore_backup 在“校验通过、即将改动”时才回调 on_touch；
            # 模拟“已开始改动后失败”，才能走到回退分支。
            if kwargs.get("on_touch"):
                kwargs["on_touch"]()
            calls.append(backup_id)
            if len(calls) == 1:
                raise RuntimeError("psql failed")

        task, maintenance_calls = self._run_task(restore_side_effect=flaky)
        self.assertEqual(task["status"], "failed")
        self.assertIn("已回退", task["message"])
        self.assertEqual(calls, ["pre-migration-014-to-044-x.sql", "pre-restore-x.sql"])
        self.assertEqual(maintenance_calls[-1], False, "回退成功后应退出维护模式")

    def test_double_failure_keeps_maintenance_on(self) -> None:
        def always_fail(backup_id, **kwargs):
            if kwargs.get("on_touch"):
                kwargs["on_touch"]()
            raise RuntimeError("psql failed")

        task, maintenance_calls = self._run_task(restore_side_effect=always_fail)
        self.assertEqual(task["status"], "failed")
        self.assertIn("保持维护模式", task["message"])
        self.assertNotIn(False, maintenance_calls, "回退也失败时绝不能关闭维护模式")


class AuthDatabaseErrorTests(unittest.TestCase):
    """认证查库失败：维护模式 503；非维护模式按 500（真缺陷不再伪装）。"""

    def _status(self) -> int | None:
        from unittest.mock import MagicMock
        from fastapi import HTTPException
        from sqlalchemy.exc import SQLAlchemyError
        from app.core import security

        class _Creds:
            credentials = "token"

        db = MagicMock()
        db.query.side_effect = SQLAlchemyError("boom")
        with patch.object(security, "decode_token_payload", return_value={"sub": "1", "ver": "0"}):
            try:
                security.get_authenticated_user(credentials=_Creds(), db=db)
            except HTTPException as exc:
                return exc.status_code
            except SQLAlchemyError:
                return 500
        return None

    def test_maintenance_mode_returns_503(self) -> None:
        maintenance.set_maintenance(True, "数据库恢复中")
        try:
            self.assertEqual(self._status(), 503)
        finally:
            maintenance.set_maintenance(False)

    def test_non_maintenance_returns_500(self) -> None:
        maintenance.set_maintenance(False)
        self.assertEqual(self._status(), 500)


if __name__ == "__main__":
    unittest.main()