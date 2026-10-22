"""Versioned manifest enforcement for the release lane (AUD11-02 / AC-R11-03).

``export-images.ps1`` writes ``manifest.json`` next to the migration
artifacts.  A manifest that only lists *some* files with hashes is not a
release contract: it accepts an incomplete package, an extra path, a
missing frontend or an empty image identity.  This validator defines the
versioned production schema and is the **single** judge used by both
runners, the package drill and the tests (AUD11-04: no drifting copies).

Schema version 2 requires, exactly:

* ``schema_version`` == 2;
* ``build_commit`` - full 40-hex, never ``development``/``unknown``;
* ``worktree_dirty`` == false and ``production_candidate`` == true
  (an export from a dirty worktree or without the source archive is
  explicitly marked non-production and is refused here);
* ``backend_image``/``backend_image_id``,
  ``frontend_image``/``frontend_image_id`` and
  ``database_image``/``database_image_id`` - non-empty names and
  ``sha256:<64 hex>`` ids (Q140: the offline package must carry the
  pgvector database image the Compose stack actually runs);
* ``frontend_build_commit`` == ``build_commit`` (both application images
  must come from the same build, AUD11-02);
* ``artifacts`` - exactly the required artifact set
  (``exam-backend.tar``, ``exam-frontend.tar``,
  ``postgres-pgvector-16-alpine.tar``, ``exam-system-source.tar``), each a
  plain basename (no separators, no ``..``, no absolute path), present next
  to the manifest and matching its recorded SHA-256.

Schema v1 (``postgres-16-alpine.tar``, no database identity) is refused: a
package produced by the old exporter cannot satisfy migration 032's
``CREATE EXTENSION vector`` on a target machine without preinstalled images,
so it must be re-exported with the matching scripts (Q140).

On success the compact identity JSON is printed on stdout (consumed by
the runners); any violation exits ``1`` with a ``FAIL-STOP:`` reason.
Standard library only, so it runs on a bare target machine.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

SCHEMA_VERSION = 2

#: The complete production artifact set.  Missing entries and unknown
#: entries are both refused: a release package is a fixed contract, not a
#: bag of files (AUD11-02).  Q140: the database artifact is the pgvector
#: image, not the stock ``postgres:16-alpine`` tar the old lane shipped.
REQUIRED_ARTIFACTS = (
    "exam-backend.tar",
    "exam-frontend.tar",
    "postgres-pgvector-16-alpine.tar",
    "exam-system-source.tar",
)

_COMMIT_PATTERN = re.compile(r"^[0-9a-f]{40}$")
_IMAGE_ID_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
_NON_RELEASE_IDENTITIES = {"", "development", "unknown"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fail(reason: str) -> None:
    raise SystemExit(f"FAIL-STOP: {reason}")


def _require_image_identity(manifest: dict, role: str) -> tuple[str, str]:
    name = str(manifest.get(f"{role}_image") or "").strip()
    image_id = str(manifest.get(f"{role}_image_id") or "").strip()
    if not name:
        _fail(f"manifest has no {role}_image reference (AUD11-02)")
    if not _IMAGE_ID_PATTERN.match(image_id):
        _fail(
            f"manifest {role}_image_id {image_id!r} is not a sha256 image id; "
            "an empty or malformed identity cannot bind the artifact (AUD11-02)"
        )
    return name, image_id


def validate_manifest(manifest_path: Path) -> dict[str, object]:
    if not manifest_path.is_file():
        _fail(f"manifest not found: {manifest_path}")
    try:
        # utf-8-sig: PowerShell 5.1 Out-File -Encoding utf8 emits a BOM, so
        # manifests written on Windows carry one (AUD10-02 field finding).
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        _fail(f"manifest unreadable: {exc}")
    if not isinstance(manifest, dict):
        _fail("manifest is not a JSON object")

    version = manifest.get("schema_version")
    if version != SCHEMA_VERSION:
        _fail(
            f"manifest schema_version is {version!r}, expected {SCHEMA_VERSION}; "
            "regenerate the package with the matching export script (AUD11-02)"
        )

    build_commit = str(manifest.get("build_commit") or "").strip()
    if build_commit.lower() in _NON_RELEASE_IDENTITIES or not _COMMIT_PATTERN.match(build_commit):
        _fail(f"manifest build_commit {build_commit!r} is not a full 40-hex commit")

    if manifest.get("worktree_dirty"):
        _fail("manifest says worktree_dirty=true; a dirty-worktree export is never a release")
    if manifest.get("production_candidate") is not True:
        _fail(
            "manifest production_candidate is not true; non-production packages "
            "(dirty worktree or missing source archive) must never enter the release lane"
        )

    backend_name, backend_id = _require_image_identity(manifest, "backend")
    frontend_name, frontend_id = _require_image_identity(manifest, "frontend")
    database_name, database_id = _require_image_identity(manifest, "database")
    frontend_commit = str(manifest.get("frontend_build_commit") or "").strip()
    if frontend_commit != build_commit:
        _fail(
            f"frontend_build_commit {frontend_commit!r} does not equal build_commit "
            f"{build_commit!r}; a current backend with a stale frontend is not one build "
            "(AUD11-02)"
        )

    package_dir = manifest_path.parent
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict) or not artifacts:
        _fail("manifest lists no artifacts to verify")
    # Path safety first: a release artifact is a plain file name in the package
    # directory - never a traversal, a subdirectory or an absolute path.
    for name in artifacts:
        if name != Path(name).name or "/" in name or "\\" in name or ".." in name:
            _fail(f"artifact name {name!r} is not a plain basename (AUD11-02)")
    listed = set(artifacts)
    missing = sorted(set(REQUIRED_ARTIFACTS) - listed)
    if missing:
        _fail(f"manifest is missing required artifacts: {', '.join(missing)} (AUD11-02)")
    unknown = sorted(listed - set(REQUIRED_ARTIFACTS))
    if unknown:
        _fail(f"manifest lists unknown artifacts: {', '.join(unknown)} (AUD11-02)")

    for name in REQUIRED_ARTIFACTS:
        artifact = package_dir / name
        if not artifact.is_file():
            _fail(f"manifest artifact missing: {name}")
        actual = _sha256(artifact)
        expected = str(artifacts[name]).lower()
        if actual != expected:
            _fail(f"SHA-256 mismatch for {name}: manifest={expected} actual={actual}")

    return {
        "schema_version": SCHEMA_VERSION,
        "build_commit": build_commit,
        "backend_image": backend_name,
        "backend_image_id": backend_id,
        "frontend_image": frontend_name,
        "frontend_image_id": frontend_id,
        "database_image": database_name,
        "database_image_id": database_id,
        "frontend_build_commit": frontend_commit,
        "artifacts_verified": len(REQUIRED_ARTIFACTS),
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: verify_release_manifest.py <path/to/manifest.json>", file=sys.stderr)
        return 1
    identity = validate_manifest(Path(argv[1]))
    print(json.dumps(identity, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
