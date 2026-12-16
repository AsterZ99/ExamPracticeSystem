"""P0：隔离测试库的活体自检。

默认**跳过**；设置 `AI_TEST_DATABASE_URL`（来自 `scripts/ai_test_env.sh url`）后才执行：
    cd backend
    AI_TEST_DATABASE_URL="$(bash ../scripts/ai_test_env.sh url)" .venv/bin/python -m pytest tests/ai -v
"""

from __future__ import annotations

import os
import unittest

from sqlalchemy import NullPool, create_engine, text

from .guard import AI_TEST_DATABASE_URL_ENV, EXPECTED_DATABASE_NAME, check_database_target, require_ai_test_target

SKIP_REASON = (
    f"设置 {AI_TEST_DATABASE_URL_ENV}（bash scripts/ai_test_env.sh url 的输出）后才会跑真库用例"
)


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class AiTestEnvironmentLiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # 守卫不合格就直接失败：宁可红，也不要在不是隔离库的目标上跑。
        cls.target = require_ai_test_target()
        cls.url = os.environ[AI_TEST_DATABASE_URL_ENV]
        cls.engine = create_engine(cls.url, poolclass=NullPool)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def _scalar(self, sql: str) -> object:
        with self.engine.begin() as connection:
            return connection.execute(text(sql)).scalar_one()

    def _execute(self, sql: str) -> None:
        """执行不返回行的语句（DDL 等）——它们不能用 scalar_one() 取结果。"""

        with self.engine.begin() as connection:
            connection.execute(text(sql))

    def test_connected_database_is_the_isolated_one(self) -> None:
        self.assertEqual(self._scalar("select current_database();"), EXPECTED_DATABASE_NAME)
        self.assertIn(self.target.host, {"127.0.0.1", "localhost", "::1"})
        self.assertEqual(self.target.database, EXPECTED_DATABASE_NAME)

    def test_server_is_postgresql_16(self) -> None:
        self.assertTrue(str(self._scalar("select version();")).startswith("PostgreSQL 16"))

    def test_pgvector_extension_is_available(self) -> None:
        available = int(
            self._scalar("select count(*) from pg_available_extensions where name = 'vector';")
        )
        self.assertEqual(available, 1, "隔离库里没有可用的 pgvector 扩展")

    def test_halfvec_and_hnsw_are_usable(self) -> None:
        """2560 维超 vector 上限，必须依赖 halfvec；索引依赖 hnsw AM。"""

        self._execute("create extension if not exists vector;")
        halfvec = int(self._scalar("select count(*) from pg_type where typname = 'halfvec';"))
        hnsw = int(self._scalar("select count(*) from pg_am where amname = 'hnsw';"))
        self.assertEqual(halfvec, 1, "halfvec 类型不可用")
        self.assertEqual(hnsw, 1, "hnsw 索引 AM 不可用")

    def test_collation_actual_version_is_reported(self) -> None:
        """记录底座实际的 collation 版本：换 glibc 底座后这条是排序语义变化的观测点。"""

        actual = self._scalar(
            "select pg_database_collation_actual_version(oid) from pg_database "
            "where datname = current_database();"
        )
        self.assertIsNotNone(actual)

    def test_alembic_version_table_exists(self) -> None:
        self.assertEqual(
            int(self._scalar("select count(*) from information_schema.tables "
                             "where table_schema = 'public' and table_name = 'alembic_version';")),
            1,
        )

    def test_test_database_is_not_the_application_database(self) -> None:
        """双向确认：应用配置的 DATABASE_URL 不能就是这个测试库。"""

        try:
            from app.core.config import settings
        except Exception as exc:  # pragma: no cover - 未导出必填项时
            self.skipTest(f"无法导入应用配置：{exc}")

        application_url = str(settings.DATABASE_URL).strip()
        self.assertNotEqual(application_url, self.url)
        self.assertTrue(
            check_database_target(application_url),
            "应用的 DATABASE_URL 本身就是一个合格的隔离测试库，说明配置接反了",
        )


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
