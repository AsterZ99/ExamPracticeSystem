from sqlalchemy import Column, Integer, JSON, DateTime, ForeignKey, String, UniqueConstraint, func
from app.core.database import Base


class PracticeAttempt(Base):
    __tablename__ = "practice_attempts"

    __table_args__ = (
        UniqueConstraint("user_id", "event_id", name="uq_practice_attempts_user_event"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id_snapshot = Column(Integer, nullable=True)
    username_snapshot = Column(String(50), nullable=True)
    bank_id = Column(Integer, ForeignKey("question_banks.id", ondelete="SET NULL"), nullable=True)
    bank_id_snapshot = Column(Integer, nullable=True)
    bank_name_snapshot = Column(String(100), nullable=True)
    answers = Column(JSON, nullable=False)
    question_snapshot = Column(JSON, nullable=True)
    correct_count = Column(Integer, default=0)
    total_count = Column(Integer, default=0)
    # Optional for old clients; new clients send a stable event ID so network
    # retries cannot create duplicate practice records.
    event_id = Column(String(128), nullable=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now())
