from sqlalchemy import Boolean, Column, Integer, String, JSON, DateTime, func
from app.core.database import Base


class QuestionBank(Base):
    __tablename__ = "question_banks"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    description = Column(String(500), default="")
    source_config = Column(JSON, nullable=True)
    sort_order = Column(Integer, nullable=False, default=0, server_default="0", index=True)
    is_default = Column(Boolean, nullable=False, default=False, server_default="false", index=True)
    create_time = Column(DateTime(timezone=True), server_default=func.now())
