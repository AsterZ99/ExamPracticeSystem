from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings

# PostgreSQL stores ``timestamptz`` values as instants.  Set each application
# connection's display/session timezone so ORM timestamps are serialized as
# Beijing time instead of inheriting the database/container UTC default.
engine = create_engine(
    settings.DATABASE_URL,
    connect_args={"options": "-c timezone=Asia/Shanghai"},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
