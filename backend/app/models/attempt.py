from sqlalchemy import Column, Integer, JSON, DateTime, ForeignKey, func
from app.core.database import Base


class Attempt(Base):
    __tablename__ = "attempts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    answers = Column(JSON, nullable=False)
    score = Column(Integer, default=0)
    total_score = Column(Integer, nullable=True)
    question_ids = Column(JSON, nullable=True)
    question_snapshot = Column(JSON, nullable=True)
    session_id = Column(Integer, ForeignKey("exam_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now())
