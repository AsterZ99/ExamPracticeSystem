"""P5 审核产物：管理员接受候选后，题目级的**正式**来源引用。

与暂存区 `ai_proposal_citations` 的关系（`AiMcpIntegration.md` §5.9）：
暂存引用随候选生命周期（候选被驳回即无意义），正式引用在**接受**的
同一事务里从暂存复制落定（AC-AI-32），此后题目详情/审核页读这里。

- `question_id` 外键 CASCADE：引用是题目的附属资料，跟题目走。
- `chunk_id` 外键 CASCADE：原文块消失（资料重建/删除）时引用同步失效，
  不留悬空行。
- `source_version_id` 是快照值（无外键），语义与暂存区一致。
- `(question_id, chunk_id, ordinal)` 唯一：同一题对同一块的同一序号
  只有一条 —— 重复接受引用同一证据的多份候选不会堆出重复行
  （应用层 upsert：命中既有行时替换版本与摘录）。
- Q111：整表是题目的**当前依据集合**——接受候选时在同一审批事务内
  替换整题引用集合，本次接受未使用的旧行被删除，不保留历次接受的
  行级痕迹（历次来源追溯走审计记录）。
- Q113：**无引用候选例外**——格式/结构/语言类候选不带 citation 时视为
  「本次不主张新依据」：原引用集合原样保留（不删旧行），只有携带引用
  的候选才触发整组替换。
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)

from app.core.database import Base


class QuestionSourceCitation(Base):
    __tablename__ = "question_source_citations"

    id = Column(BigInteger, primary_key=True)
    question_id = Column(
        Integer,
        ForeignKey(
            "questions.id",
            name="fk_question_source_citations_question_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    chunk_id = Column(
        Integer,
        ForeignKey(
            "source_chunks.id",
            name="fk_question_source_citations_chunk_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    #: 引用当时的资料版本（快照值；版本行不可变，删除资料随 chunk 级联）。
    source_version_id = Column(Integer, nullable=False)
    ordinal = Column(Integer, nullable=False, default=0)
    excerpt = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "question_id",
            "chunk_id",
            "ordinal",
            name="uq_question_source_citations_position",
        ),
        Index("ix_question_source_citations_id", "id"),
        Index("ix_question_source_citations_question", "question_id"),
    )
