from sqlalchemy import Column, Integer, DateTime, func
from app.core.database import Base


class Wrong(Base):
    __tablename__ = "wrongs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    question_id = Column(Integer, nullable=False)
    last_attempt = Column(DateTime(timezone=True), server_default=func.now())
    wrong_count = Column(Integer, default=1)
