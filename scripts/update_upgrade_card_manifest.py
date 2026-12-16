#!/usr/bin/env python3
"""Q153：从 `manifest.json` 同步升级卡 §0 的包身份（build_commit / 三镜像 ID / 四制品 SHA）。

出包脚本在生成 manifest 后调用本脚本，把卡面 §0 更新为**本次包**的实际身份，
再由 `verify_upgrade_card_manifest.py` 逐项校验（fail-stop），杜绝卡面写旧包身份。

    python3 scripts/update_upgrade_card_manifest.py <manifest.json> <card.md>
"""

from __future__ import annotations

import json
import re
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
            print("FAIL: 未找到升级卡", file=sys.stderr)
            return 1
        card_path = cards[-1]

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    text = card_path.read_text(encoding="utf-8")
    build_commit = manifest["build_commit"]

    text = re.sub(
        r"\| build_commit \|.*\|",
        f"| build_commit | `{build_commit}`（= {build_commit[:7]}） |",
        text,
        count=1,
    )
    text = re.sub(
        r"\| backend_image / id \|.*\|",
        f"| backend_image / id | `{manifest['backend_image']}` / `{manifest['backend_image_id']}` |",
        text,
        count=1,
    )
    text = re.sub(
        r"\| frontend_image / id \|.*\|",
        f"| frontend_image / id | `{manifest['frontend_image']}` / `{manifest['frontend_image_id']}` |",
        text,
        count=1,
    )
    text = re.sub(
        r"\| database_image / id \|.*\|",
        f"| database_image / id | `{manifest['database_image']}` / `{manifest['database_image_id']}` |",
        text,
        count=1,
    )
    for name, digest in (manifest.get("artifacts") or {}).items():
        # 保留“大小”列，只替换最后的 SHA-256 列。
        text = re.sub(
            rf"\| `{re.escape(name)}` \| ([^|]+) \| [^|]+ \|",
            rf"| `{name}` | \1 | `{digest}` |",
            text,
            count=1,
        )

    card_path.write_text(text, encoding="utf-8")
    print(f"[card] 已用 manifest 更新 {card_path.name} §0（build_commit={build_commit[:7]}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
