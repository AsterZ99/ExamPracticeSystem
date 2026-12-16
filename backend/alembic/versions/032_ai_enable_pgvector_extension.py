"""enable the pgvector extension for the AI foundation

Revision ID: 032
Revises: 031
Create Date: 2026-09-23

**为什么单独开一个 revision，而不是并进 `031`。**
`031` 已经推送到远端。给它换个内容却留同一个版本号，会让任何已经跑过旧 `031`
的库在 `alembic_version` 上「说谎」—— 版本号一致，但扩展的实际状态不同，
这种静默发散正是本项目最忌讳的一类问题。所以按 append-only 处理。

**为什么扩展由迁移来建，而不是交给部署脚本或人手。**
`AiMcpIntegration.md` §14.2 的口径是「迁移采用 expand-only：新增表、**扩展**和索引」，
扩展的创建者被明确指派给迁移。而 §16.1 的 AC-AI-02 要求应用能在
「保留新增表和 extension」的前提下运行 —— P1 的 head 上若没有这个扩展，
这条验收从一开始就没有可验的前提（此前只有 `scripts/ai_p0_pgvector_precheck.sh`
和 `ai_migration_drill.sh` 在验证流程里手工 `create extension`，部署路径上无人负责）。

**配套前置条件。**
本迁移要求数据库底座自带 pgvector 制品。§14.2 已选定自建等效镜像
（`docker/pgvector-pg16-alpine/`，制品 `epcs-postgres-pgvector:16-alpine-0.8.6`），
**但该镜像尚未接线到 compose**。因此在镜像换上前，这条迁移只应在隔离测试库
与未来的候选环境上跑；换底座与本次 AI 迁移必须同批发布，顺序是「先换镜像、后跑迁移」。
扩展不可用时本迁移会失败并阻断启动 —— 这是有意为之的 fail-fast。

**为什么 downgrade 是空操作。**
§14.2 明确「不在紧急回滚中删除 extension」。应用回滚靠关闭三个功能开关完成，
不靠删扩展；而且 P2 的向量列与索引都建立在这个扩展之上，在 downgrade 里
`drop extension` 会顺带把它们全部炸掉。所以这里**故意什么都不删**，
只把版本号退回去，扩展与既有数据原样保留。
"""

from alembic import op


revision = "032"
down_revision = "031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # `IF NOT EXISTS` 让这条迁移在「扩展已由运维先行安装」的库上同样安全，
    # 也不会因为重复执行而报错。
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    # 有意留空，理由见模块 docstring（§14.2：回滚不删 extension）。
    pass
