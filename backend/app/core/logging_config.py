import logging
import sys
from collections import deque
from datetime import datetime
from threading import RLock

from app.core.time import BEIJING_TZ


_MAX_RECENT_LOGS = 5000
_recent_logs: deque[dict[str, str]] = deque(maxlen=_MAX_RECENT_LOGS)
_recent_logs_lock = RLock()
_QUIET_ACCESS_PATHS = (
    "/api/v1/about/health",
    "/api/v1/about/health/logs",
    "/api/v1/about/health/logs/export",
)


class BeijingFormatter(logging.Formatter):
    """Format every backend log timestamp in Beijing time."""

    def formatTime(self, record, datefmt=None):  # noqa: N802 - logging API name
        value = datetime.fromtimestamp(record.created, tz=BEIJING_TZ)
        return value.strftime(datefmt or "%Y-%m-%d %H:%M:%S")


class RecentLogHandler(logging.Handler):
    """Keep a bounded in-memory copy for the administrator health page."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            if record.exc_info:
                message = f"{message}\n{self.formatter.formatException(record.exc_info)}"
            entry = {
                "timestamp": datetime.fromtimestamp(record.created, tz=BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S"),
                "level": record.levelname,
                "logger": record.name,
                "message": message[:12000],
            }
            with _recent_logs_lock:
                _recent_logs.append(entry)
        except Exception:
            # Logging must never break the request that produced the record.
            self.handleError(record)


class QuietAccessFilter(logging.Filter):
    """Keep health-page polling from filling the request log feed."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name != "uvicorn.access":
            return True
        message = record.getMessage()
        is_quiet_success = any(f" {path}" in message for path in _QUIET_ACCESS_PATHS) and '" 200' in message
        return not is_quiet_success


def get_recent_logs(limit: int = 200) -> list[dict[str, str]]:
    """Return the newest bounded set in chronological order for auto-scroll."""
    safe_limit = max(1, min(limit, _MAX_RECENT_LOGS))
    with _recent_logs_lock:
        return list(_recent_logs)[-safe_limit:]


def format_recent_logs(limit: int = 1000) -> str:
    lines = []
    for entry in get_recent_logs(limit):
        lines.append(
            f"{entry['timestamp']} | {entry['level']:<5} | "
            f"{entry['logger']} | {entry['message']}"
        )
    return "\n".join(lines) + ("\n" if lines else "")


def setup_logging() -> None:
    formatter = BeijingFormatter(
        fmt="%(asctime)s | %(levelname)-5s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(QuietAccessFilter())
    recent_handler = RecentLogHandler()
    recent_handler.setFormatter(formatter)
    recent_handler.addFilter(QuietAccessFilter())

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    # Avoid duplicate handlers if setup is called again.
    root.handlers = [stream_handler, recent_handler]

    # Uvicorn configures its own non-propagating loggers before importing the
    # application. Attach the same Beijing formatter and memory buffer so
    # startup/access logs are visible in the same feed as application logs.
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(logger_name)
        uvicorn_logger.handlers = [stream_handler, recent_handler]
        uvicorn_logger.setLevel(logging.INFO)
        uvicorn_logger.propagate = False

    # Quiet down noisy libs
    logging.getLogger("passlib").setLevel(logging.WARNING)
    logging.getLogger("alembic").setLevel(logging.WARNING)


def bj_now() -> str:
    """Return Beijing-time string for logging."""
    t = datetime.now(BEIJING_TZ)
    return t.strftime("%Y-%m-%d %H:%M:%S")
