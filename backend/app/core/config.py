from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str = Field(..., min_length=1)
    SECRET_KEY: str = Field(..., min_length=32)
    ADMIN_PASSWORD: str = Field(..., min_length=6, max_length=128)
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    # SQLAlchemy pool controls are configurable so deployments can tune
    # connection pressure independently from application code.
    DB_POOL_PRE_PING: bool = True
    DB_POOL_SIZE: int = Field(10, ge=1, le=100)
    DB_MAX_OVERFLOW: int = Field(10, ge=0, le=200)
    DB_POOL_TIMEOUT: float = Field(5.0, gt=0, le=300)
    STATISTICS_CACHE_TTL_SECONDS: float = Field(60.0, ge=0, le=3600)
    STATISTICS_CACHE_MAX_ENTRIES: int = Field(1024, ge=1, le=10_000)
    STATISTICS_CACHE_MAX_CONCURRENT: int = Field(8, ge=1, le=32)
    STATISTICS_CACHE_WAIT_TIMEOUT_SECONDS: float = Field(15.0, gt=0, le=60)
    STATISTICS_CACHE_ENQUEUE_TIMEOUT_SECONDS: float = Field(2.0, gt=0, le=5)
    # OPT-11 is staged behind explicit flags.  Writes remain off until the
    # migration/backfill parity check is complete; reads must not be enabled
    # before facts are populated in every deployment.
    STATISTICS_FACT_WRITES: bool = False
    # Q147：启动前自动备份（仅当库落后于 head 时执行）与备份保留份数。
    AUTO_BACKUP_BEFORE_MIGRATION: bool = True
    # 同 from→to 已有完整 pre-migration 备份时复用它（避免迁移失败重启循环反复全量 dump）。
    # 若希望每次启动都取新快照（例如失败后有人手工改过数据），置 false。
    AUTO_BACKUP_REUSE: bool = True
    DB_BACKUP_DIR: str = "/data/db_backups"
    DB_BACKUP_KEEP: int = Field(5, ge=1, le=100)
    STATISTICS_FACT_READS: bool = False
    # Require a signed automatic-composition preview before persistence.  It
    # can be disabled temporarily during a staged rollback, but remains on by
    # default for new deployments.
    AUTO_COMPOSE_PREVIEW_REQUIRED: bool = True
    # Practice sessions keep only IDs server-side and expire automatically.
    PRACTICE_SESSION_MAX_ACTIVE: int = Field(3, ge=1, le=20)
    PRACTICE_SESSION_TTL_MINUTES: int = Field(120, ge=5, le=24 * 60)
    PRACTICE_SESSION_PAGE_SIZE: int = Field(50, ge=10, le=200)
    # Upload limits are intentionally explicit and shared by the API and the
    # reverse proxy.  The parser reads files in chunks and validates ZIP
    # metadata before openpyxl/python-docx gets a chance to expand it.
    UPLOAD_MAX_BYTES: int = Field(10 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)
    UPLOAD_MAX_UNCOMPRESSED_BYTES: int = Field(50 * 1024 * 1024, ge=1024, le=500 * 1024 * 1024)
    UPLOAD_MAX_ARCHIVE_MEMBERS: int = Field(20_000, ge=10, le=200_000)
    UPLOAD_MAX_ROWS: int = Field(100_000, ge=100, le=1_000_000)
    # AI 基础建设（P0）。三个功能开关默认关闭：在对应验收项（AC-AI-01～37）全部通过前，
    # 任何部署都不得把它们置为 true（docs/requirements/AiMcpIntegration.md §14.1、§19）。
    AI_SOURCE_ENABLED: bool = False
    AI_EMBEDDING_ENABLED: bool = False
    MCP_ENABLED: bool = False
    # 原文与抽取产物的存储根。P1 起使用；测试必须使用临时目录，
    # 由 backend/tests/ai/guard.py 强制校验（AC-AI-03：测试环境不得触达生产原文目录）。
    SOURCE_STORAGE_ROOT: str = "/data/source_documents"
    # 单份 PDF 的最大页数；抽取期超过即结构化失败，不写半成品（§6.1）。
    SOURCE_MAX_PAGES: int = Field(2000, ge=1, le=50_000)
    # Embedding 服务（P2，§7.3）。`EMBEDDING_BASE_URL` 刻意**不给一个看起来能用的默认值**：
    # 留空 + 取用时校验，比默认指向 localhost 更安全 —— 后者会让「没配就悄悄连本机」
    # 这种错误在生产上难以发现。维度必须与 `app/models/embedding.py` 的列契约一致，
    # 一致性在 `app/core/features.py` 里校验（那里能同时 import 到两边，避免循环依赖）。
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_MODEL: str = "Qwen3-Embedding-4B-f16.gguf"
    EMBEDDING_DIMENSION: int = Field(2560, ge=1, le=16_000)
    # §7.3 的初始值：文档侧批量 8、并发 1，容量测试（AC-AI-14）后再调。
    EMBEDDING_BATCH_SIZE: int = Field(8, ge=1, le=512)
    EMBEDDING_MAX_CONCURRENT: int = Field(1, ge=1, le=32)
    EMBEDDING_TIMEOUT_SECONDS: float = Field(60.0, gt=0, le=600)

    class Config:
        env_file = ".env"
        # The repository root .env also carries Docker-only POSTGRES_*/port
        # variables.  Ignore those unrelated settings when maintenance
        # scripts load the same file from the project root.
        extra = "ignore"


settings = Settings()
