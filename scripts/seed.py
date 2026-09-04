"""Seed default admin user.

Usage:
    cd backend && uv run python ../scripts/seed.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.core.database import SessionLocal  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.models.user import User  # noqa: E402


def main():
    db = SessionLocal()
    try:
        existing = db.query(User).filter(User.username == "admin").first()
        if existing:
            print("Admin user already exists.")
            return
        user = User(
            username="admin",
            password_hash=hash_password(settings.ADMIN_PASSWORD),
            role="admin",
            must_change_password=True,
        )
        db.add(user)
        db.commit()
        print("Admin user created; use ADMIN_PASSWORD and change it on first login.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
