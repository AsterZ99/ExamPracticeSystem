"""P2 信息暴露回归：``GET /api/v1/about`` 只允许管理员访问。

旧依赖是 ``require_password_ready``（任何已登录用户），响应里的
``system``（主机名 / 操作系统 / Python 版本 / 进程运行时长 / CPU、内存、磁盘明细）、
``tech_stack`` 版本号与全站业务计数都属于运维敏感信息。UI 优化后前端
``Home.vue`` 只在管理员角色下请求 ``/about``，故端点整体改挂 ``require_admin``：
普通用户在依赖层直接 403，管理员仍拿到完整响应。

``_about_cache`` 是进程级全局缓存、不带角色维度。门禁在依赖阶段先于处理器
执行，只有管理员能进入 ``get_about``，缓存里永远只有管理员响应 —— 不存在
按角色串数据的路径（本文件最后一条用例钉住这一点）。
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from app.api.v1 import about
from app.core.security import require_admin, require_password_ready

from tests.ai.fixtures import sqlite_session


def _iter_api_routes(routes):
    """摊平 FastAPI 的嵌套路由树（``include_router`` 会包一层）。"""

    for route in routes:
        nested = getattr(route, "original_router", None) or route
        children = getattr(nested, "routes", None)
        if children:
            yield from _iter_api_routes(children)
        elif hasattr(route, "dependant"):
            yield route


def _depends_on(dependant, target) -> bool:
    """在依赖树里递归查找某个依赖函数。"""

    if getattr(dependant, "call", None) is target:
        return True
    return any(_depends_on(child, target) for child in getattr(dependant, "dependencies", []))


def _about_route():
    from app.main import app

    routes = [route for route in _iter_api_routes(app.routes) if route.path == "/about"]
    if len(routes) != 1:
        raise AssertionError(f"期望恰好一个 /about 路由，实际 {len(routes)} 个")
    return routes[0]


def _user(role: str) -> SimpleNamespace:
    # require_admin / require_*_ready 真正会读的两个字段。
    return SimpleNamespace(role=role, must_change_password=False)


class AboutRouteWiringTests(unittest.TestCase):
    """路由依赖本身：``/about`` 必须挂 require_admin，而不是裸的 ready 门禁。"""

    def test_about_root_route_depends_on_require_admin(self) -> None:
        route = _about_route()
        self.assertTrue(
            _depends_on(route.dependant, require_admin),
            "/about 没有挂 require_admin 依赖",
        )
        # 直接依赖必须就是 require_admin，而不是旧的 require_*_ready。
        direct = [getattr(dep.call, "__name__", "") for dep in route.dependant.dependencies]
        self.assertIn("require_admin", direct)
        self.assertNotIn(
            require_password_ready.__name__,
            direct,
            "/about 的直接鉴权依赖仍是 require_*_ready（任何已登录用户）",
        )

    def test_ordinary_user_is_rejected_with_403_by_the_gate(self) -> None:
        with self.assertRaises(HTTPException) as caught:
            require_admin(_user("user"))
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(caught.exception.detail, "Admin only")

    def test_admin_user_passes_the_gate(self) -> None:
        admin = _user("admin")
        self.assertIs(require_admin(admin), admin)


class AboutPayloadTests(unittest.TestCase):
    """管理员仍拿完整内容；这份内容就是旧响应里最敏感的那几块。"""

    def setUp(self) -> None:
        about._about_cache = None

    def tearDown(self) -> None:
        about._about_cache = None

    def test_admin_receives_the_full_payload(self) -> None:
        with sqlite_session() as db:
            payload = about.get_about(db=db, _=_user("admin"))

        self.assertEqual(payload["build_time"], about._BUILD_TIME)
        # 全站业务计数 + 技术栈版本 + 运维系统明细都仍对管理员返回。
        self.assertEqual(
            set(payload["stats"]),
            {"users", "question_banks", "questions", "exams", "attempts", "practice_questions"},
        )
        self.assertEqual(set(payload["tech_stack"]), {"backend", "frontend", "infra"})
        self.assertIn("version", payload["tech_stack"]["backend"])
        self.assertEqual(
            set(payload["system"]),
            {"platform", "python_version", "hostname", "uptime_seconds", "cpu", "memory", "disk"},
        )
        self.assertIn("hostname", payload["system"])
        self.assertIn("physical_cores", payload["system"]["cpu"])

    def test_cached_admin_payload_is_never_reachable_without_the_admin_gate(self) -> None:
        """缓存不分角色：安全性来自「管理员门禁先于 get_about 执行」。

        管理员调用后 ``_about_cache`` 里躺着完整响应；普通用户在依赖阶段即被
        require_admin 403 拦下，根本不会走到读缓存的处理器。
        """
        with sqlite_session() as db:
            first = about.get_about(db=db, _=_user("admin"))
        self.assertIsNotNone(about._about_cache)
        self.assertIs(about._about_cache[1], first)

        # 非管理员永远过不了这道门 —— 缓存里的完整响应对它不可达。
        with self.assertRaises(HTTPException) as caught:
            require_admin(_user("user"))
        self.assertEqual(caught.exception.status_code, 403)

        # 路由上唯一直接鉴权依赖就是 require_admin（门禁在处理器之前）。
        routes = _about_route().dependant.dependencies
        self.assertIn(require_admin, [dep.call for dep in routes])


if __name__ == "__main__":
    unittest.main()
