from sqlalchemy import Column, Integer, String, Text, JSON, ForeignKey
from app.core.database import Base


class Question(Base):
    __tablename__ = "questions"

    id = Column(Integer, primary_key=True, index=True)
    type = Column(String(20), nullable=False)  # single | multiple | judge | fill | essay
    content = Column(Text, nullable=False)
    options = Column(JSON, nullable=True)
    answer = Column(Text, nullable=False)
    tags = Column(JSON, default=list)
    bank_id = Column(Integer, ForeignKey("question_banks.id", ondelete="SET NULL"), nullable=True, index=True)
    explanation = Column(Text, nullable=True)
    #: 解析来源：'ai'（AI 候选经审批写入）| 'human'（人工/导入/知识补充）| NULL（历史数据）。
    explanation_origin = Column(String(10), nullable=True)
