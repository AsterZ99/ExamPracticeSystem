from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings

# PostgreSQL stores ``timestamptz`` values as instants.  Set each application
# connection's display/session timezone so ORM timestamps are serialized as
# Beijing time instead of inheriting the database/container UTC default.
_is_sqlite = settings.DATABASE_URL.lower().startswith("sqlite")
_engine_options = {
    "connect_args": {} if _is_sqlite else {"options": "-c timezone=Asia/Shanghai"},
    "pool_pre_ping": settings.DB_POOL_PRE_PING,
}
if not _is_sqlite:
    # SQLite's in-process pools do not accept PostgreSQL QueuePool options.
    _engine_options.update(
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_timeout=settings.DB_POOL_TIMEOUT,
    )
engine = create_engine(settings.DATABASE_URL, **_engine_options)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
