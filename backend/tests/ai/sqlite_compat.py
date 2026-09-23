"""无 PostgreSQL 的单测车道所需的 SQLite 兼容垫片。

**为什么需要它。** `AiMcpIntegration.md` §5 规定这批表的自增主键是 `bigint PK`，
迁移 031 也照此建表，所以模型里必须是 `BigInteger` —— 换成一个普通的 `Integer`
会让模型与设计文档/迁移对不上，评审时是一处货真价实的不一致。

但 SQLite 的自增**只对声明成 `INTEGER PRIMARY KEY` 的列生效**（那才是 rowid 的别名）。
`BIGINT NOT NULL, PRIMARY KEY (id)` 只是"一个 NOT NULL 的主键列"，SQLite 不会替它生成值，
于是插入不带 id 的行会撞 `NOT NULL constraint failed`。仓库里现有代码之所以没踩到，
是因为 `answer_facts` 的 sqlite 用例**全部显式传 id**，而它的生产写入方
（`app/services/answer_facts.py`）根本没有 sqlite 用例 —— 是块空白，不是约定。

**做法。** 只改 SQLite 方言的渲染结果：`BigInteger` → `INTEGER`。
PostgreSQL 侧一个字节都不变（仍是 `BIGINT`），生产模型也不用为了测试而变形。
SQLAlchemy 判定"这一列是否自增"看的是**模型里的类型对象**（`BigInteger` 是
`Integer` 的子类），而不是渲染出来的名字，所以 SQLite 会正常走 `lastrowid` 回填。

只影响同进程内 SQLite 的连接；PostgreSQL 断言类的用例完全不受影响。
"""

from __future__ import annotations

from sqlalchemy import BigInteger
from sqlalchemy.ext.compiler import compiles


@compiles(BigInteger, "sqlite")
def _render_big_integer_as_integer(type_: BigInteger, compiler: object, **kwargs: object) -> str:
    """在 SQLite 下把 `BIGINT` 渲染成 `INTEGER`，使主键重新成为 rowid 别名。"""

    return "INTEGER"
