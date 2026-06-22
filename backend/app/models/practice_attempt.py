from sqlalchemy import Column, Integer, JSON, DateTime, ForeignKey, func
from app.core.database import Base


class PracticeAttempt(Base):
    __tablename__ = "practice_attempts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    bank_id = Column(Integer, ForeignKey("question_banks.id", ondelete="SET NULL"), nullable=True)
    answers = Column(JSON, nullable=False)
    correct_count = Column(Integer, default=0)
    total_count = Column(Integer, default=0)
    timestamp = Column(DateTime(timezone=True), server_default=func.now())
