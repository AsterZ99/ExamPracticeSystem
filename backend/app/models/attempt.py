from sqlalchemy import Column, Integer, JSON, DateTime, ForeignKey, String, func
from app.core.database import Base


class Attempt(Base):
    __tablename__ = "attempts"

    id = Column(Integer, primary_key=True, index=True)
    # Nullable live references keep immutable history after account/exam
    # deletion.  The *_snapshot fields are the display identity at submission.
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id_snapshot = Column(Integer, nullable=True)
    username_snapshot = Column(String(50), nullable=True)
    exam_name_snapshot = Column(String(100), nullable=True)
    # Immutable exam-bank identity used by SQL statistics after an exam or
    # bank is renamed/deleted.  Legacy rows may remain NULL until the
    # restartable backfill is run; global exam metrics never depend on it.
    bank_id_snapshot = Column(Integer, nullable=True, index=True)
    bank_name_snapshot = Column(String(100), nullable=True)
    answers = Column(JSON, nullable=False)
    score = Column(Integer, default=0)
    total_score = Column(Integer, nullable=True)
    question_ids = Column(JSON, nullable=True)
    question_snapshot = Column(JSON, nullable=True)
    # A partial unique index (migration 024) guarantees one immutable result
    # for each server-owned exam session while preserving legacy NULL rows.
    session_id = Column(Integer, ForeignKey("exam_sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now())
