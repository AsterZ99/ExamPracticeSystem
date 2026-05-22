from sqlalchemy import Column, Integer, String, DateTime, func
from app.core.database import Base


class QuestionBank(Base):
    __tablename__ = "question_banks"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    description = Column(String(500), default="")
    create_time = Column(DateTime(timezone=True), server_default=func.now())
