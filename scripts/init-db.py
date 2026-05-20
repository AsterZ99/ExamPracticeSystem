"""Initialize database tables.

Usage:
    cd backend && uv run python ../scripts/init-db.py
    cd backend && uv run python scripts/init-db.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.core.database import engine, Base  # noqa: E402
from app.models import *  # noqa: F401, F403, E402


def main():
    Base.metadata.create_all(bind=engine)
    print(f"Tables created ({engine.url.drivername}).")


if __name__ == "__main__":
    main()
