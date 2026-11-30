"""Lock ops assets against silent drift (audit 2026-11-29).

These are cheap source/behaviour guards:

* the backend image must stay pinned to the Debian release the PGDG apt source
  targets (``slim-trixie``); a revert to the floating ``slim`` tag silently
  breaks image builds when upstream moves to another release;
* the availability probe must default to the **unauthenticated** ``/health``
  endpoint — ``/api/v1/about/health`` requires an admin token and would make the
  probe fail permanently.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class OpsAssetTests(unittest.TestCase):
    def test_dockerfile_base_is_pinned_to_trixie(self) -> None:
        dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("FROM python:3.13-slim-trixie", dockerfile)
        # 不允许再出现未钉发行版的浮动 tag。
        for line in dockerfile.splitlines():
            if line.strip().startswith("FROM python:"):
                self.assertNotEqual(line.strip(), "FROM python:3.13-slim")

    def test_health_probe_defaults_to_unauthenticated_endpoint(self) -> None:
        script = (ROOT / "scripts" / "health_watch.sh").read_text(encoding="utf-8")
        self.assertIn("127.0.0.1:8000/health", script)
        # 明确禁止把需要管理员令牌的端点当默认探针。
        self.assertNotIn("127.0.0.1:8000/api/v1/about/health", script)

    def test_health_probe_is_executable(self) -> None:
        import os
        import stat
        mode = os.stat(ROOT / "scripts" / "health_watch.sh").st_mode
        self.assertTrue(mode & stat.S_IXOTH, "探针必须对其他用户可执行（cron 常用其他用户）")
        self.assertTrue(mode & stat.S_IROTH, "探针必须对其他用户可读")


class HealthProbeThresholdTests(unittest.TestCase):
    """阈值规则（1..1000、拒绝空值）的行为断言，直接执行脚本验证退出码。"""

    def _run(self, threshold: str | None, state_dir: str) -> int:
        env = os.environ.copy()
        env.update({
            "HEALTH_STATE_DIR": state_dir,
            "HEALTH_BACKEND_URL": "http://127.0.0.1:1/health",
            "HEALTH_FRONTEND_URL": "http://127.0.0.1:1/",
            "HEALTH_TIMEOUT": "1",
        })
        env.pop("HEALTH_FAIL_THRESHOLD", None)
        if threshold is not None:
            env["HEALTH_FAIL_THRESHOLD"] = threshold
        result = subprocess.run(
            ["bash", str(ROOT / "scripts" / "health_watch.sh")],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return result.returncode

    def test_invalid_thresholds_exit_64(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            for value in ("0", "1001", "abc", "3.0", "1e3", "", "99999999999999999999"):
                with self.subTest(value=value):
                    self.assertEqual(self._run(value, directory), 64)

    def test_valid_thresholds_are_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            for value in ("1", "1000"):
                with self.subTest(value=value):
                    self.assertNotEqual(self._run(value, directory), 64)
            self.assertNotEqual(self._run(None, directory), 64, "未设置时应回落到默认 3")


if __name__ == "__main__":
    unittest.main()