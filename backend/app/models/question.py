from sqlalchemy import Column, Integer, String, Text, JSON, ForeignKey
from app.core.database import Base


class Question(Base):
    __tablename__ = "questions"

    id = Column(Integer, primary_key=True, index=True)
    type = Column(String(20), nullable=False)  # single | multiple | judge | fill | essay
    content = Column(Text, nullable=False)
    options = Column(JSON, nullable=True)
    answer = Column(Text, nullable=False)
    score = Column(Integer, default=1)
    tags = Column(JSON, default=list)
    difficulty = Column(Integer, default=1)
    bank_id = Column(Integer, ForeignKey("question_banks.id", ondelete="SET NULL"), nullable=True, index=True)
    explanation = Column(Text, nullable=True)
