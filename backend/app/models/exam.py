from sqlalchemy import Column, Integer, String, DateTime, JSON, func
from app.core.database import Base


class Exam(Base):
    __tablename__ = "exams"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    question_ids = Column(JSON, nullable=False)
    duration_minutes = Column(Integer, default=30)
    create_time = Column(DateTime(timezone=True), server_default=func.now())
