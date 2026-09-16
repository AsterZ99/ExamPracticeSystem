"""Manifest enforcement for the release runners (AUD10-02 / AC-R10-03).

``export-images.ps1`` writes ``manifest.json`` next to the migration
artifacts.  The runners must not just read ``build_commit`` out of it -
that makes the manifest a label instead of a gate.  This validator turns
the manifest into an executable check:

* the file must exist, parse and carry a full 40-hex ``build_commit``;
* ``worktree_dirty: true`` refuses (a dirty-worktree export is never a
  production candidate);
* every listed artifact must exist next to the manifest and its SHA-256
  must match exactly;
* a listed source archive must exist (the runners rely on it for the
  updated scripts this validator itself comes from).

Exit codes: ``0`` valid (the compact identity JSON is printed on stdout,
consumed by ``release.sh``), ``1`` any check failed.  Standard library
only, so it runs on a bare target machine before any dependency exists.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

_COMMIT_PATTERN = re.compile(r"^[0-9a-f]{40}$")
_NON_RELEASE_IDENTITIES = {"", "development", "unknown"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_manifest(manifest_path: Path) -> dict[str, object]:
    if not manifest_path.is_file():
        raise SystemExit(f"FAIL-STOP: manifest not found: {manifest_path}")
    try:
        # utf-8-sig: PowerShell 5.1 Out-File -Encoding utf8 emits a BOM, so
        # manifests written on Windows carry one (AUD10-02 field finding).
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"FAIL-STOP: manifest unreadable: {exc}") from exc
    if not isinstance(manifest, dict):
        raise SystemExit("FAIL-STOP: manifest is not a JSON object")

    build_commit = str(manifest.get("build_commit") or "").strip()
    if build_commit.lower() in _NON_RELEASE_IDENTITIES or not _COMMIT_PATTERN.match(build_commit):
        raise SystemExit(
            f"FAIL-STOP: manifest build_commit {build_commit!r} is not a full 40-hex commit"
        )
    if manifest.get("worktree_dirty"):
        raise SystemExit(
            "FAIL-STOP: manifest says worktree_dirty=true; a dirty-worktree export "
            "is never a production candidate"
        )

    package_dir = manifest_path.parent
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict) or not artifacts:
        raise SystemExit("FAIL-STOP: manifest lists no artifacts to verify")
    verified = 0
    for name, expected in artifacts.items():
        artifact = package_dir / str(name)
        if not artifact.is_file():
            raise SystemExit(f"FAIL-STOP: manifest artifact missing: {name}")
        actual = _sha256(artifact)
        if actual != str(expected).lower():
            raise SystemExit(
                f"FAIL-STOP: SHA-256 mismatch for {name}: manifest={expected} actual={actual}"
            )
        verified += 1

    return {
        "build_commit": build_commit,
        "backend_image_id": str(manifest.get("backend_image_id") or ""),
        "backend_image": str(manifest.get("backend_image") or ""),
        "artifacts_verified": verified,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: verify_release_manifest.py <path/to/manifest.json>", file=sys.stderr)
        return 1
    identity = validate_manifest(Path(argv[1]))
    print(json.dumps(identity, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
