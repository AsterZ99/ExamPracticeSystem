import logging
import sys
from datetime import datetime

from app.core.time import BEIJING_TZ


class BeijingFormatter(logging.Formatter):
    """Format every backend log timestamp in Beijing time."""

    def formatTime(self, record, datefmt=None):  # noqa: N802 - logging API name
        value = datetime.fromtimestamp(record.created, tz=BEIJING_TZ)
        return value.strftime(datefmt or "%Y-%m-%d %H:%M:%S")


def setup_logging() -> None:
    formatter = BeijingFormatter(
        fmt="%(asctime)s | %(levelname)-5s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    # Avoid duplicate handlers if setup is called again
    if not root.handlers:
        root.addHandler(handler)
    else:
        root.handlers = [handler]

    # Quiet down noisy libs
    logging.getLogger("passlib").setLevel(logging.WARNING)
    logging.getLogger("alembic").setLevel(logging.WARNING)


def bj_now() -> str:
    """Return Beijing-time string for logging."""
    t = datetime.now(BEIJING_TZ)
    return t.strftime("%Y-%m-%d %H:%M:%S")
