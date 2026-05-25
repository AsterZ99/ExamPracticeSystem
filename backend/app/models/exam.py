from sqlalchemy import Column, Integer, String, DateTime, JSON, Boolean, ForeignKey, func
from app.core.database import Base


class Exam(Base):
    __tablename__ = "exams"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    question_ids = Column(JSON, nullable=False, default=[])
    duration_minutes = Column(Integer, default=30)
    creator_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    is_official = Column(Boolean, default=False)
    visibility = Column(String(20), default="private")
    bank_id = Column(Integer, ForeignKey("question_banks.id", ondelete="SET NULL"), nullable=True, index=True)
    create_time = Column(DateTime(timezone=True), server_default=func.now())
