from sqlalchemy import Column, Integer, String, ForeignKey
from app.core.database import Base


class ExamSection(Base):
    __tablename__ = "exam_sections"

    id = Column(Integer, primary_key=True, index=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False)
    question_type = Column(String(20), nullable=False)
    question_count = Column(Integer, nullable=False)
    score_per_question = Column(Integer, nullable=False)
