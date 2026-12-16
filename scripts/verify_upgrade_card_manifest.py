#!/usr/bin/env python3
"""Q153：校验升级卡 §0 的包身份与 `manifest.json` **逐项一致**。

出包后运行，防止“卡面写了旧包的镜像 ID / 制品 SHA”这类手工更新遗漏：

    python3 scripts/verify_upgrade_card_manifest.py
    python3 scripts/verify_upgrade_card_manifest.py <manifest.json> <card.md>

缺省比对 `migration_package/manifest.json` 与 `docs/runbooks/` 下最新的
`IntranetUpgradeCard_014to0*.md`。任何一项在卡面文本里找不到即失败（退出码 1）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> int:
    manifest_path = Path(argv[1]) if len(argv) > 1 else ROOT / "migration_package" / "manifest.json"
    if len(argv) > 2:
        card_path = Path(argv[2])
    else:
        cards = sorted(
            (ROOT / "docs" / "runbooks").glob("IntranetUpgradeCard_014to0*.md"),
            key=lambda path: path.stat().st_mtime,
        )
        if not cards:
            print("FAIL: 未找到升级卡 IntranetUpgradeCard_014to0*.md", file=sys.stderr)
            return 1
        card_path = cards[-1]

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    text = card_path.read_text(encoding="utf-8")

    checks: dict[str, str] = {
        "build_commit": manifest["build_commit"],
        "backend_image_id": manifest["backend_image_id"].replace("sha256:", ""),
        "frontend_image_id": manifest["frontend_image_id"].replace("sha256:", ""),
        "database_image_id": manifest["database_image_id"].replace("sha256:", ""),
    }
    for name, digest in (manifest.get("artifacts") or {}).items():
        checks[f"artifact:{name}"] = digest

    missing = [name for name, value in checks.items() if value not in text]
    print(f"manifest: {manifest_path}")
    print(f"card:     {card_path}")
    if missing:
        for name in missing:
            print(f"  ✗ {name} 未在卡面找到（或值不一致）")
        print(f"FAIL: {len(missing)}/{len(checks)} 项不一致")
        return 1
    print(f"PASS: {len(checks)} 项身份与 manifest 全部一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
