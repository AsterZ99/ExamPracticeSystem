# syntax=docker/dockerfile:1
#
# 在**与生产同底座**（postgres:16-alpine / musl）的前提下加入 pgvector。
#
# 为什么不用官方 `pgvector/pgvector:pg16`：
#   那个镜像基于 Debian(glibc)。换过去会让既有文本 btree 索引的排序语义**静默**变化 ——
#   两边的 datcollate 都写着 en_US.utf8，但 musl 侧实际是字节序；且 musl 侧
#   datcollversion=NULL，PostgreSQL 因此**不报** collation 版本不匹配。
#   详见 docs/requirements/AiMcpIntegration.md §18 风险 8、
#   docs/requirements/AiFoundationProgress.md §3.3。
#   本镜像是 postgres:16-alpine + 编译扩展，**底座 / locale / PG 版本逐项不变**。
#
# 多阶段：builder 编译（含 LLVM bitcode，与底座 --with-llvm 保持一致），
#         final 用同一个干净底座，只拷进 pgvector 产物，镜像里不留编译器与源码。
#
# 不要直接 `docker build`：请走 build.sh —— 它负责先取源码包并校验 sha256，
# 并把底座摘要与产物摘要写进构建清单。

ARG POSTGRES_IMAGE=postgres:16-alpine

# ---------------------------------------------------------------------------
FROM ${POSTGRES_IMAGE} AS builder
ARG PGVECTOR_VERSION=0.8.6

# 源码包由 build.sh 放进构建上下文（已校验 sha256）
COPY pgvector-${PGVECTOR_VERSION}.tar.gz /tmp/pgvector.tar.gz

RUN set -eux; \
    # build-base: make/gcc；clang21+llvm21-dev: 底座是 --with-llvm 编的，
    # 不装它们 PGXS 就无法产出 bitcode，会与官方镜像产生差异
    apk add --no-cache --virtual .build-deps build-base clang21 llvm21-dev; \
    mkdir -p /build; \
    tar -xzf /tmp/pgvector.tar.gz -C /build; \
    cd /build/pgvector-${PGVECTOR_VERSION}; \
    # 断言源码包版本与预期一致，避免"拿错 tag 却构建成功"
    grep -q "^EXTVERSION = ${PGVECTOR_VERSION}$" Makefile; \
    make -j"$(nproc)"; \
    make install DESTDIR=/stage; \
    # 断言产物真的落到 staged 目录（防止 install 静默什么都没做）
    test -f /stage/usr/local/lib/postgresql/vector.so; \
    test -f /stage/usr/local/share/postgresql/extension/vector.control; \
    apk del --no-network .build-deps

# ---------------------------------------------------------------------------
FROM ${POSTGRES_IMAGE}

ARG PGVECTOR_VERSION=0.8.6

LABEL org.opencontainers.image.title="postgres 16 (alpine) + pgvector" \
      org.opencontainers.image.description="与 postgres:16-alpine 同底座、附 pgvector，保持 musl/locale 语义不变" \
      com.exampractice.pgvector.version="${PGVECTOR_VERSION}"

# /stage 下只有 pgvector 的产物（staging 目录起始为空），且路径与真实安装位置一致
COPY --from=builder /stage/usr/local/ /usr/local/

# 构建期自检。
# ⚠️ 这里**不要**用 `ldd`/`ld.so` 去"验证能不能加载"：PostgreSQL 扩展模块会引用
# palloc / errstart / table_open 这类**只存在于 postgres 可执行文件里**的服务端符号，
# 任何动态加载器单独加载它都必然报一堆 `symbol not found` —— 那是预期行为，不是缺陷。
# 真正"能不能用"只在运行时才能证明（见 scripts/pg_base_image_ab.sh 里的 create extension）。
RUN set -eux; \
    test -s /usr/local/lib/postgresql/vector.so; \
    test -f /usr/local/share/postgresql/extension/vector.control; \
    grep -q "default_version = '${PGVECTOR_VERSION}'" \
        /usr/local/share/postgresql/extension/vector.control; \
    # 是真实的 ELF 共享对象（只读前 4 字节魔数，不加载它）
    head -c 4 /usr/local/lib/postgresql/vector.so | grep -q 'ELF'; \
    # 扩展的版本化 SQL 安装脚本必须齐全（缺了就 create extension 时会失败）
    ls /usr/local/share/postgresql/extension/vector--*.sql >/dev/null; \
    echo "installed sql files: $(ls /usr/local/share/postgresql/extension/vector--*.sql | wc -l)"; \
    echo "installed bitcode   : $(ls /usr/local/lib/postgresql/bitcode/vector/*.bc 2>/dev/null | wc -l)"; \
    pg_config --version
