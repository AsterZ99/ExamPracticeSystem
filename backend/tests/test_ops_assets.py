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


if __name__ == "__main__":
    unittest.main()