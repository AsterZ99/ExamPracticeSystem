"""第六轮审计 Q72/Q74 的负向用例（纯本地，不连任何数据库）。

Q72：演练 Python 入口必须在**任何连接/worker 启动之前**拒绝非隔离测试库目标
（缺失 URL、生产库名、局域网主机）。这里直接加载
`scripts/ai_fullchain_drill.py` 的 `validate_target`，断言三类坏目标都返回
非空拒绝理由、隔离测试库 URL 返回空列表 —— 与 `test_isolation_guard.py`
对 `guard.check_database_target` 的既有覆盖互为印证：守卫本身 + 入口真的调用了守卫。

Q74：`FullChainDrill.check()` 收到 False 时必须**只记录不抛异常**，
失败判定进入 `results`（随后由 `run()` 汇总并保留现场），不会静默丢失。
"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT_PATH = _REPO_ROOT / "scripts" / "ai_fullchain_drill.py"

_ISOLATED_URL = "postgresql://ai_test:ai-test-only-not-a-secret@127.0.0.1:55436/exam_system_ai_test"


def _load_drill_module():
    spec = importlib.util.spec_from_file_location("ai_fullchain_drill", _SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DrillTargetValidationTests(unittest.TestCase):
    """演练入口的隔离校验（Q72）：坏目标在任何连接之前被拒。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load_drill_module()

    def test_missing_url_is_rejected(self) -> None:
        self.assertTrue(self.mod.validate_target(None), "缺失 URL 必须被拒绝")
        self.assertTrue(self.mod.validate_target(""), "空 URL 必须被拒绝")

    def test_production_database_name_is_rejected(self) -> None:
        problems = self.mod.validate_target(
            "postgresql://u:p@127.0.0.1:5432/exam_system"
        )
        self.assertTrue(
            any("生产库名" in problem for problem in problems),
            f"生产库名必须被拒绝，实际理由：{problems}",
        )

    def test_lan_host_is_rejected(self) -> None:
        problems = self.mod.validate_target(
            "postgresql://u:p@192.168.5.10:5432/exam_system_ai_test"
        )
        self.assertTrue(
            any("回环" in problem for problem in problems),
            f"局域网主机必须被拒绝，实际理由：{problems}",
        )

    def test_wrong_database_name_is_rejected(self) -> None:
        problems = self.mod.validate_target(
            "postgresql://u:p@127.0.0.1:5432/exam_system_prod"
        )
        self.assertTrue(problems, "非测试库名必须被拒绝")

    def test_isolated_target_passes(self) -> None:
        self.assertEqual(self.mod.validate_target(_ISOLATED_URL), [])


class DrillCheckRecordingTests(unittest.TestCase):
    """Q74：check(False) 只记录不抛异常，失败判定可被汇总。"""

    def test_failed_check_is_recorded_without_raising(self) -> None:
        mod = _load_drill_module()
        drill = mod.FullChainDrill.__new__(mod.FullChainDrill)  # 跳过 __init__（纯本地）
        drill.results = []
        ok = drill.check("负向判定样例", False, "detail-x")
        self.assertFalse(ok)
        self.assertEqual(drill.results, [("负向判定样例", False, "detail-x")])

    def test_passed_check_is_recorded(self) -> None:
        mod = _load_drill_module()
        drill = mod.FullChainDrill.__new__(mod.FullChainDrill)
        drill.results = []
        self.assertTrue(drill.check("正向判定样例", True))
        self.assertEqual(drill.results, [("正向判定样例", True, "")])


if __name__ == "__main__":
    unittest.main()
