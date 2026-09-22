"""P0：文件存储临时目录与测试清理机制。

断言两件事：
1. 临时存储根与生产 `SOURCE_STORAGE_ROOT` 不是同一个值（结构上不可能写到生产原文目录）；
2. 退出上下文后目录**确实**被删除，且清理失败会显式报错 ——
   不允许出现"以为清理了、其实留了一堆原文副本"。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from .guard import check_storage_root
from .storage import (
    DOCUMENTED_PRODUCTION_STORAGE_ROOT,
    StorageRootCleanupError,
    production_storage_root,
    remove_storage_root,
    temporary_storage_root,
)


class ProductionStorageRootTests(unittest.TestCase):
    def test_production_root_is_configured_as_an_absolute_path(self) -> None:
        root = production_storage_root()
        self.assertTrue(root)
        self.assertTrue(root.startswith("/"), root)

    def test_guard_rejects_the_configured_production_root(self) -> None:
        root = production_storage_root()
        problems = check_storage_root(root, production_root=root)
        self.assertTrue(problems)
        self.assertTrue(any("等于生产存储根" in problem for problem in problems), problems)

    def test_documented_default_matches_the_plan(self) -> None:
        self.assertEqual(DOCUMENTED_PRODUCTION_STORAGE_ROOT, "/data/source_documents")


class TemporaryStorageRootTests(unittest.TestCase):
    def test_yields_a_usable_root_and_removes_it_afterwards(self) -> None:
        with temporary_storage_root() as root:
            captured = root
            self.assertTrue(root.is_dir())
            # 与生产根不同 —— 测试写文件不可能落到生产原文目录。
            self.assertNotEqual(str(root), production_storage_root())
            (root / "doc-1" / "v1").mkdir(parents=True)
            (root / "doc-1" / "v1" / "original.pdf").write_bytes(b"%PDF-1.7 drill")
            self.assertTrue((root / "doc-1" / "v1" / "original.pdf").is_file())

        self.assertFalse(captured.exists(), f"临时存储根没有被清理：{captured}")

    def test_each_call_gets_a_fresh_root(self) -> None:
        with temporary_storage_root() as first:
            first_path = str(first)
        with temporary_storage_root() as second:
            self.assertNotEqual(first_path, str(second))
            self.assertFalse(Path(first_path).exists())

    def test_roots_live_under_the_system_temp_directory(self) -> None:
        with temporary_storage_root() as root:
            self.assertTrue(
                str(root.resolve()).startswith(str(Path(tempfile.gettempdir()).resolve())),
                f"临时存储根没有落在系统临时目录下：{root}",
            )

    def test_cleanup_still_runs_when_the_test_body_raises(self) -> None:
        """异常路径也必须清理干净，否则失败用例会留下原文副本。"""

        with self.assertRaises(RuntimeError):
            with temporary_storage_root() as root:
                captured = root
                (root / "leftover.txt").write_text("x", encoding="utf-8")
                raise RuntimeError("boom")
        self.assertFalse(captured.exists(), f"异常路径没有清理：{captured}")


class RemoveStorageRootTests(unittest.TestCase):
    def test_is_idempotent(self) -> None:
        base = Path(tempfile.mkdtemp(prefix="epcs-ai-source-manual-"))
        (base / "source_documents").mkdir()
        remove_storage_root(base)
        self.assertFalse(base.exists())
        remove_storage_root(base)  # 再删一次不应该抛

    def test_raises_when_the_directory_survives_removal(self) -> None:
        """清理失败必须显式报错：把目录设成只读，rmtree 删不掉里面的条目。"""

        base = Path(tempfile.mkdtemp(prefix="epcs-ai-source-locked-"))
        survivor = base / "source_documents"
        survivor.mkdir()
        (survivor / "keep.txt").write_text("x", encoding="utf-8")
        survivor.chmod(0o500)
        try:
            with self.assertRaises(StorageRootCleanupError) as ctx:
                remove_storage_root(survivor)
            self.assertIn("没有被清理", str(ctx.exception))
        finally:
            survivor.chmod(0o700)
            remove_storage_root(base)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
