from sqlalchemy import Column, Integer, JSON, DateTime, ForeignKey, String, func

from app.core.database import Base


class ExamSession(Base):
    __tablename__ = "exam_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    question_ids = Column(JSON, nullable=False)
    question_snapshot = Column(JSON, nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(20), nullable=False, default="active", server_default="active", index=True)
    draft_answers = Column(JSON, nullable=False, default=dict, server_default="{}")
    marked_question_ids = Column(JSON, nullable=False, default=list, server_default="[]")
    draft_updated_at = Column(DateTime(timezone=True), nullable=True)
    submission_reason = Column(String(20), nullable=True)
    # Monotonically increasing version for optimistic locking of drafts.  A
    # client must send the revision it last observed before its write can be
    # accepted; this prevents out-of-order requests from overwriting a newer
    # answer/mark state from another tab or device.
    revision = Column(Integer, nullable=False, default=0, server_default="0")
