"""AI 测试用的「文件存储临时根 + 清理机制」（P0）。

`AiMcpIntegration.md` P0 要求「建立文件存储临时目录及测试清理机制」。
这里的要点不是"建个临时目录"，而是：

1. 临时根必须**先通过隔离守卫**（不能等于 / 不能位于生产存储根之上，见 `guard.py`）；
2. 清理必须**可验证** —— 删完要断言目录真的没了，删不掉就抛错，
   不允许"以为清理了、其实留了一堆原文副本"；
3. 测试里拿到的根目录与生产 `SOURCE_STORAGE_ROOT` **不是同一个值**，
   这样"测试写到了生产原文目录"这件事在结构上不可能发生。
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .guard import check_storage_root

#: 文档 §14.1 给出的生产默认存储根；配置无法导入时作为回退值。
DOCUMENTED_PRODUCTION_STORAGE_ROOT = "/data/source_documents"


class StorageRootCleanupError(RuntimeError):
    """临时存储根不合格或清理失败。"""


def production_storage_root() -> str:
    """读取应用配置里的生产存储根。

    配置模块需要 DATABASE_URL 等必填项才能导入；在没导出这些变量的环境里
    （例如只跑守卫单测）回退到文档默认值，避免把"读不到配置"误判成"没有生产根"。
    """

    try:
        from app.core.config import settings
    except Exception:  # pragma: no cover - 取决于测试环境是否导出了必填项
        return DOCUMENTED_PRODUCTION_STORAGE_ROOT
    return str(settings.SOURCE_STORAGE_ROOT)


@contextmanager
def temporary_storage_root(*, prefix: str = "epcs-ai-source-") -> Iterator[Path]:
    """产出一次性存储根，退出时删除并校验删除结果。"""

    production = production_storage_root()
    base = Path(tempfile.mkdtemp(prefix=prefix))
    root = base / "source_documents"
    root.mkdir()

    problems = check_storage_root(root, production_root=production)
    if problems:
        shutil.rmtree(base, ignore_errors=True)
        raise StorageRootCleanupError(f"临时存储根未通过隔离守卫：{problems}")

    try:
        yield root
    finally:
        remove_storage_root(base)


def remove_storage_root(path: str | Path) -> None:
    """删除测试存储根并断言已删除；失败即抛错，不静默残留。"""

    target = Path(path)
    shutil.rmtree(target, ignore_errors=True)
    if target.exists():
        raise StorageRootCleanupError(f"测试存储根没有被清理，仍存在：{target}")
