from sqlalchemy import Column, Integer, String, DateTime, JSON, ForeignKey, func
from sqlalchemy.orm import relationship
from app.core.database import Base


class Exam(Base):
    __tablename__ = "exams"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    question_ids = Column(JSON, nullable=False, default=[])
    duration_minutes = Column(Integer, default=30)
    creator_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    visibility = Column(String(20), default="private")
    bank_id = Column(Integer, ForeignKey("question_banks.id", ondelete="SET NULL"), nullable=True, index=True)
    create_time = Column(DateTime(timezone=True), server_default=func.now())
    sections = relationship("ExamSection", backref="exam", lazy="selectin")
