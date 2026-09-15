from sqlalchemy import Boolean, Column, Integer, String, DateTime, func
from app.core.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    password_hash = Column(String(128), nullable=False)
    role = Column(String(20), default="user")  # user | admin
    must_change_password = Column(Boolean, nullable=False, server_default="false", default=False)
    # Incremented whenever credentials are changed or an administrator
    # revokes sessions.  JWTs carry this value and are rejected when stale.
    token_version = Column(Integer, nullable=False, server_default="0", default=0)
    create_time = Column(DateTime(timezone=True), server_default=func.now())
