"""AC-AI-03：测试环境不能连到生产数据库 / 生产原文目录。

这些是纯字符串与路径断言，不需要数据库，因此在任何环境都能跑；
真正的"连不上生产"是由守卫在建立连接之前拒绝目标来保证的。
"""

from __future__ import annotations

import os
import unittest

from .guard import (
    AI_TEST_DATABASE_URL_ENV,
    EXPECTED_DATABASE_NAME,
    check_database_target,
    check_storage_root,
    parse_database_url,
    require_ai_test_target,
)

CASE_URL = "postgresql://ai_test:ai-test-only-not-a-secret@127.0.0.1:55436/exam_system_ai_test"


class DatabaseTargetTests(unittest.TestCase):
    def test_parses_host_port_user_and_database(self) -> None:
        target = parse_database_url(CASE_URL)
        self.assertEqual(target.scheme, "postgresql")
        self.assertEqual(target.host, "127.0.0.1")
        self.assertEqual(target.port, 55436)
        self.assertEqual(target.database, EXPECTED_DATABASE_NAME)
        self.assertEqual(target.user, "ai_test")


class CheckDatabaseTargetTests(unittest.TestCase):
    def test_accepts_the_documented_isolated_test_url(self) -> None:
        self.assertEqual(check_database_target(CASE_URL), [])

    def test_accepts_localhost_alias(self) -> None:
        url = CASE_URL.replace("127.0.0.1", "localhost")
        self.assertEqual(check_database_target(url), [])

    def test_refuses_the_production_database_name(self) -> None:
        url = CASE_URL.replace(EXPECTED_DATABASE_NAME, "exam_system")
        problems = check_database_target(url)
        self.assertTrue(problems)
        self.assertTrue(any("生产库名" in problem for problem in problems), problems)

    def test_refuses_the_compose_service_hostname(self) -> None:
        """`db` 只在 compose 内网里解析 —— 它一定不是隔离测试库。"""

        url = CASE_URL.replace("127.0.0.1", "db")
        problems = check_database_target(url)
        self.assertTrue(problems)
        self.assertTrue(any("回环地址" in problem for problem in problems), problems)

    def test_refuses_a_lan_address(self) -> None:
        url = CASE_URL.replace("127.0.0.1", "192.168.5.5")
        problems = check_database_target(url)
        self.assertTrue(any("回环地址" in problem for problem in problems), problems)

    def test_refuses_an_empty_url(self) -> None:
        problems = check_database_target("")
        self.assertTrue(problems)
        self.assertTrue(any(AI_TEST_DATABASE_URL_ENV in problem for problem in problems), problems)

    def test_refuses_sqlite(self) -> None:
        problems = check_database_target("sqlite:///./test.db")
        self.assertTrue(problems)
        self.assertTrue(any("scheme" in problem for problem in problems), problems)

    def test_refuses_a_different_throwaway_database(self) -> None:
        """parity fixture 用的库是给别的车道准备的，不能被当成 AI 测试库。"""

        url = CASE_URL.replace(EXPECTED_DATABASE_NAME, "exam_system_parity")
        problems = check_database_target(url)
        self.assertTrue(any(EXPECTED_DATABASE_NAME in problem for problem in problems), problems)

    def test_refuses_a_url_without_database(self) -> None:
        problems = check_database_target("postgresql://ai_test:pw@127.0.0.1:55436/")
        self.assertTrue(any("库名" in problem for problem in problems), problems)


class CheckStorageRootTests(unittest.TestCase):
    def test_accepts_a_temp_directory(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "source_documents"
            self.assertEqual(check_storage_root(root, production_root="/data/source_documents"), [])

    def test_refuses_the_production_root_itself(self) -> None:
        problems = check_storage_root("/data/source_documents", production_root="/data/source_documents")
        self.assertTrue(problems)
        self.assertTrue(any("等于生产存储根" in problem for problem in problems), problems)

    def test_refuses_a_parent_of_the_production_root(self) -> None:
        problems = check_storage_root("/data", production_root="/data/source_documents")
        self.assertTrue(problems)
        self.assertTrue(any("父目录" in problem for problem in problems), problems)

    def test_refuses_any_container_only_path(self) -> None:
        problems = check_storage_root(
            "/data/source_documents/tenant-1", production_root="/srv/prod/source_documents"
        )
        self.assertTrue(any("容器内路径" in problem for problem in problems), problems)

    def test_refuses_an_empty_root(self) -> None:
        self.assertTrue(check_storage_root("", production_root="/data/source_documents"))


class RequireAiTestTargetTests(unittest.TestCase):
    def test_raises_with_every_reason_when_the_target_is_wrong(self) -> None:
        with self.assertRaises(RuntimeError) as ctx:
            require_ai_test_target("postgresql://u:p@db:5432/exam_system")
        message = str(ctx.exception)
        self.assertIn("回环地址", message)
        self.assertIn("生产库名", message)

    def test_reads_the_environment_variable(self) -> None:
        target = require_ai_test_target(environ={AI_TEST_DATABASE_URL_ENV: CASE_URL})
        self.assertEqual(target.database, EXPECTED_DATABASE_NAME)

    def test_missing_environment_variable_is_reported_as_empty_target(self) -> None:
        with self.assertRaises(RuntimeError) as ctx:
            require_ai_test_target(environ={})
        self.assertIn(AI_TEST_DATABASE_URL_ENV, str(ctx.exception))

    def test_live_environment_target_is_checked_too(self) -> None:
        """真的导出了 AI_TEST_DATABASE_URL 时，它本身也必须合格。"""

        url = os.environ.get(AI_TEST_DATABASE_URL_ENV, "")
        if not url:
            self.skipTest(f"{AI_TEST_DATABASE_URL_ENV} 未设置")
        self.assertEqual(check_database_target(url), [])


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
