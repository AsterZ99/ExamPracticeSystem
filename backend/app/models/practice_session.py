from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, func

from app.core.database import Base


class PracticeSession(Base):
    """A server-owned, stable question order for a practice/browse run.

    The question IDs are intentionally stored separately from question
    content.  This keeps the create response small while ensuring a refresh
    cannot reshuffle a user's run.
    """

    __tablename__ = "practice_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    mode = Column(String(20), nullable=False, default="practice", server_default="practice")
    question_ids = Column(JSON, nullable=False)
    question_types = Column(JSON, nullable=False)
    config = Column(JSON, nullable=False, default=dict, server_default="{}")
    answers = Column(JSON, nullable=False, default=dict, server_default="{}")
    shuffle_seed = Column(Integer, nullable=False)
    total_count = Column(Integer, nullable=False)
    status = Column(String(20), nullable=False, default="active", server_default="active", index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_access_at = Column(DateTime(timezone=True), nullable=True)
