"""Q148：统计面板查询索引（个人看板 / 排行榜 / 管理员看板）

Revision ID: 045
Revises: 044
Create Date: 2026-12-07

生产走 legacy 直查路径（`STATISTICS_FACT_READS=false`），个人看板/排行榜/管理员看板
都会按用户与时间扫描 `attempts` / `practice_attempts`。审计（2026-12）确认：

- `attempts.user_id_snapshot`、`attempts.timestamp`、`practice_attempts.user_id_snapshot`、
  `practice_attempts.timestamp`、`practice_attempts.bank_id_snapshot`、`wrongs(user_id, mastered)`
  都没有索引，`OR(user_id, user_id_snapshot)` 中一支无索引 → PostgreSQL 退化为整表扫描；
- 这是**纯加法**：只建索引，不改数据、不改查询语义。

生产用 `CREATE INDEX CONCURRENTLY` 避免长时间锁表（需 autocommit block）；SQLite
（测试/轻量环境）不支持 CONCURRENTLY，走普通建索引分支。

**运维提醒**：`CREATE INDEX CONCURRENTLY IF NOT EXISTS` 若上次建索引被中断留下
invalid index，会静默跳过、永不重建。迁移前检测：

    SELECT indexrelid::regclass, indrelid::regclass
    FROM pg_index WHERE NOT indisvalid;

并用 `REINDEX INDEX CONCURRENTLY <index>` 重建。
"""

from alembic import op


revision = "045"
down_revision = "044"
branch_labels = None
depends_on = None

#: (index name, table, columns SQL, partial WHERE clause or None)
_INDEXES: tuple[tuple[str, str, str, str | None], ...] = (
    (
        "ix_attempts_user_id_snapshot",
        "attempts",
        "user_id_snapshot",
        "user_id_snapshot IS NOT NULL",
    ),
    ("ix_attempts_timestamp_id", "attempts", '"timestamp" DESC, id DESC', None),
    (
        "ix_practice_attempts_user_id_snapshot",
        "practice_attempts",
        "user_id_snapshot",
        "user_id_snapshot IS NOT NULL",
    ),
    (
        "ix_practice_attempts_timestamp_id",
        "practice_attempts",
        '"timestamp" DESC, id DESC',
        None,
    ),
    (
        "ix_practice_attempts_bank_id_snapshot",
        "practice_attempts",
        "bank_id_snapshot",
        None,
    ),
    ("ix_wrongs_user_id_mastered", "wrongs", "user_id, mastered", None),
)


def _statement(action: str, name: str, table: str, columns: str, where: str | None) -> str:
    if action == "create":
        sql = f"CREATE INDEX {name} ON {table} ({columns})"
        return sql + (f" WHERE {where}" if where else "")
    return f"DROP INDEX IF EXISTS {name}"


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        for name, table, columns, where in _INDEXES:
            op.execute(_statement("create", name, table, columns, where))
        return
    # CONCURRENTLY 不能在事务块内执行：用 autocommit block 逐条建。
    with op.get_context().autocommit_block():
        for name, table, columns, where in _INDEXES:
            op.execute(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {table} ({columns})"
                       + (f" WHERE {where}" if where else ""))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        for name, _table, _columns, _where in _INDEXES:
            op.execute(f"DROP INDEX IF EXISTS {name}")
        return
    with op.get_context().autocommit_block():
        for name, _table, _columns, _where in _INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")