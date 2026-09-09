from sqlalchemy import Column, Integer, String, DateTime, JSON, Boolean, ForeignKey, func
from sqlalchemy.orm import relationship
from app.core.database import Base


class Exam(Base):
    __tablename__ = "exams"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    question_ids = Column(JSON, nullable=False, default=[])
    duration_minutes = Column(Integer, default=30)
    creator_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    visibility = Column(String(20), default="private")
    shuffle_options = Column(Boolean, nullable=False, server_default="false", default=False)
    # A bank is part of an exam's meaning. Deleting it must be blocked rather
    # than silently turning an existing exam into an all-banks exam.
    bank_id = Column(Integer, ForeignKey("question_banks.id", ondelete="RESTRICT"), nullable=True, index=True)
    create_time = Column(DateTime(timezone=True), server_default=func.now())
    sections = relationship("ExamSection", backref="exam", lazy="selectin")
    creator = relationship("User", foreign_keys=[creator_id], lazy="selectin")
