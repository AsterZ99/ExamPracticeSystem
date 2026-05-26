import logging
import sys
from datetime import datetime, timezone


def setup_logging() -> None:
    formatter = logging.Formatter(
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
    t = datetime.now(timezone.utc).astimezone()
    return t.strftime("%Y-%m-%d %H:%M:%S")
