"""Q147: process-local maintenance mode.

During a page-triggered database restore the application must stop serving
business traffic: the restore replays a ``--clean`` dump, which drops and
recreates every table.  A single process-local flag is enough here because the
deployment runs one backend process; the middleware installed in
``app.main`` rejects everything except the endpoints an operator still needs
(login, the restore API itself, health/identity probes).
"""

from __future__ import annotations

import threading
import time
from typing import Any

_LOCK = threading.Lock()
_STATE: dict[str, Any] = {"active": False, "reason": "", "started_at": None}

#: Paths that stay reachable while maintenance mode is on.  Prefix matching is
#: deliberate: ``/api/v1/admin/database`` covers status/list/restore, and
#: ``/api/v1/about/health`` covers the health sub-routes.
ALLOWED_PREFIXES = (
    "/api/v1/users/login",
    "/api/v1/users/refresh",
    "/api/v1/admin/database",
    "/api/v1/about/health",
    "/api/v1/about/release-identity",
    "/health",
)


def set_maintenance(active: bool, reason: str = "") -> None:
    with _LOCK:
        _STATE["active"] = bool(active)
        _STATE["reason"] = reason if active else ""
        _STATE["started_at"] = time.time() if active else None


def is_maintenance() -> bool:
    with _LOCK:
        return bool(_STATE["active"])


def state() -> dict[str, Any]:
    with _LOCK:
        return dict(_STATE)


def is_allowed_path(path: str) -> bool:
    if path == "/health" or path.startswith("/health/"):
        return True
    return any(path == prefix or path.startswith(prefix) for prefix in ALLOWED_PREFIXES)