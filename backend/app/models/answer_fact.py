from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)

from app.core.database import Base


class AnswerFact(Base):
    """Immutable, one-row-per-question answer event used by statistics.

    The snapshot columns intentionally duplicate display identity.  They keep
    historical statistics readable after users, exams, banks or questions are
    deleted, while the source records remain the authoritative result detail.
    """

    __tablename__ = "answer_facts"

    __table_args__ = (
        CheckConstraint("source_type IN ('exam', 'practice')", name="ck_answer_facts_source_type"),
        UniqueConstraint(
            "source_type",
            "source_id",
            "question_id_snapshot",
            name="uq_answer_facts_source_question",
        ),
        Index("ix_answer_facts_bank_answered_at", "bank_id_snapshot", "answered_at"),
        Index("ix_answer_facts_user_answered_at", "user_id_snapshot", "answered_at"),
        Index("ix_answer_facts_question_correct", "question_id_snapshot", "is_correct"),
        Index("ix_answer_facts_bank_type_correct", "bank_id_snapshot", "question_type", "is_correct"),
        Index("ix_answer_facts_source", "source_type", "source_id"),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    source_type = Column(String(16), nullable=False)
    source_id = Column(Integer, nullable=False)
    user_id_snapshot = Column(Integer, nullable=True)
    username_snapshot = Column(String(50), nullable=True)
    exam_id_snapshot = Column(Integer, nullable=True)
    exam_name_snapshot = Column(String(100), nullable=True)
    bank_id_snapshot = Column(Integer, nullable=True)
    bank_name_snapshot = Column(String(100), nullable=True)
    question_id_snapshot = Column(Integer, nullable=False)
    content_snapshot = Column(Text, nullable=True)
    question_type = Column(String(20), nullable=False)
    is_correct = Column(Boolean, nullable=False)
    awarded_score = Column(Integer, nullable=True)
    max_score = Column(Integer, nullable=True)
    answered_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
