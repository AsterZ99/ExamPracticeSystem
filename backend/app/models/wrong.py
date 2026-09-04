from sqlalchemy import Column, Integer, Boolean, DateTime, ForeignKey, UniqueConstraint, func
from app.core.database import Base


class Wrong(Base):
    __tablename__ = "wrongs"

    __table_args__ = (
        UniqueConstraint("user_id", "question_id", name="uq_wrongs_user_question"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    question_id = Column(Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False)
    last_attempt = Column(DateTime(timezone=True), server_default=func.now())
    wrong_count = Column(Integer, default=1)
    streak = Column(Integer, default=0)
    mastered = Column(Boolean, default=False)
