"""AC-AI-14 容量基线（Q86 容量取证）—— 隔离测试库上的规模化实测。

数据集：10,000 资料 / ≥100,000 chunks（每资料 1 个 ready 版本、10 个分块），
2560 维 halfvec 随机向量池 + 余弦 HNSW 索引（与迁移 033 同构 DDL）。

测量项：
1. keyword / semantic / hybrid 三种检索模式的 `search_ms`（SearchOutcome.search_ms，
   即 AC-AI-14 口径的「数据库检索部分」）P50/P95/P99 与端到端 total_ms；
2. stub 模型（OpenAI 形状 /embeddings）单条查询向量的往返延迟 —— 端到端模型
   延迟的**下界记录**（真实 llama.cpp 部署后的实测另归 AC-AI-09/外部验收）；
3. Q86：单 run 累计大量批次（默认 200 批 × 5 项 = 1000 候选）下
   get_audit_status / finish_bank_audit 的时延与内存（tracemalloc 峰值 + RSS 差）。

判定：semantic 模式 `search_ms` P95 < 500ms（AC-AI-14 验收阈值）。

用法（必须显式指向隔离测试库，check_database_target 守卫）：
    DATABASE_URL=postgresql://ai_test:...@127.0.0.1:55436/exam_system_ai_test \
        .venv/bin/python ../scripts/ai_capacity_baseline.py \
        --archive-dir /tmp/capacity-baseline [--keep-data] [--skip-seed]

注意：迁移 033 的 HNSW 索引随 head 一起存在于隔离库；脚本在大批量插入前
按 pg_indexes 里记录的**实际 DDL** 落盘、插入后重建，避免 10 万行逐行维护
索引的开销，同时把索引构建时间记入报告。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import sys
import tempfile
import threading
import time
import tracemalloc
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.models.ai_audit import AiAuditRun, AiProposalBatch, AiProposalCitation, AiProposalItem  # noqa: E402
from app.models.bank_source_version import BankSourceVersion  # noqa: E402
from app.models.embedding import EMBEDDING_DIMENSION, EmbeddingProfile  # noqa: E402
from app.models.mcp_token import McpAccessToken, McpAuditEvent, hash_token  # noqa: E402
from app.models.question import Question  # noqa: E402
from app.models.question_bank import QuestionBank  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import ai_audit, ai_embedding, ai_search  # noqa: E402
from app.services.ai_embedding import EmbeddingConfig  # noqa: E402
from tests.ai.guard import check_database_target  # noqa: E402

DOC_MARKER = "容量基线资料"
STORAGE_MARKER = "cap-baseline/"
BANK_MARKER = "容量基线题库"
PROFILE_NAME = "capacity-baseline-stub"
TOKEN_MARKER = "cap_token_"
ADMIN_ID = 9903
ADMIN_USERNAME = "cap-baseline-admin"
RESUME_KEY = "cap-baseline-q86"
CHUNK_KEYWORDS = ("电磁学", "热力学", "光学", "力学")

STATUS_ITERATIONS = 30


class StubEmbeddingServer:
    """确定性 2560 维桩（OpenAI 形状 /embeddings）—— 只用于模型延迟下界记录。"""

    def __init__(self, dimension: int = EMBEDDING_DIMENSION) -> None:
        self.dimension = dimension
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                try:
                    payload = json.loads(self.rfile.read(length))
                    texts = [str(t) for t in payload["input"]]
                except Exception:  # noqa: BLE001
                    self.send_response(400)
                    self.end_headers()
                    return
                data = [
                    {"index": i, "embedding": outer.vector(t)} for i, t in enumerate(texts)
                ]
                body = json.dumps({"data": data}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = int(self.httpd.server_address[1])
        self._thread = threading.Thread(target=self.httpd.serve_forever, name="stub-emb", daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def vector(self, text_value: str) -> list[float]:
        out: list[float] = []
        seed = hashlib.sha256(text_value.encode()).digest()
        while len(out) < self.dimension:
            seed = hashlib.sha256(seed + b"|").digest()
            out.extend(b / 255.0 - 0.5 for b in seed)
        return out[: self.dimension]

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def pct(values: list[float], p: int) -> float:
    """最近邻秩百分位（p95 = 第 ceil(0.95*n) 个，与常用口径一致）。"""
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil(p / 100 * len(ordered)) - 1))
    return ordered[idx]


def stats(values: list[float]) -> dict[str, float]:
    return {
        "n": len(values),
        "p50": round(pct(values, 50), 3),
        "p95": round(pct(values, 95), 3),
        "p99": round(pct(values, 99), 3),
        "max": round(max(values), 3),
    }


def _rss_mb() -> float:
    with open("/proc/self/statm", "rb") as fh:
        pages = int(fh.read().split()[1])
    return pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)


def purge_baseline(db: Session, *, dataset: bool = True) -> None:
    """按前缀清理上一轮基线数据（先子表后父表，不依赖 CASCADE 假设）。

    `dataset=False` 只清理演练自身的题库/运行/令牌，保留资料数据集
    （供 --skip-seed 复用）。
    """
    tokens = (
        db.query(McpAccessToken)
        .filter(
            McpAccessToken.owner_admin_id == ADMIN_ID,
            McpAccessToken.token_prefix.like(f"{TOKEN_MARKER}%"),
        )
        .all()
    )
    prefixes = [t.token_prefix for t in tokens]
    if prefixes:
        db.query(McpAuditEvent).filter(McpAuditEvent.token_prefix.in_(prefixes)).delete(
            synchronize_session=False
        )
    for t in tokens:
        db.delete(t)

    for bank in db.query(QuestionBank).filter(QuestionBank.name.like(f"{BANK_MARKER}%")).all():
        run_ids = [
            int(r)
            for (r,) in db.query(AiAuditRun.id).filter(AiAuditRun.bank_id == bank.id).all()
        ]
        for rid in run_ids:
            db.query(AiProposalCitation).filter(
                AiProposalCitation.item_id.in_(
                    db.query(AiProposalItem.id).filter(AiProposalItem.run_id == rid)
                )
            ).delete(synchronize_session=False)
            db.query(AiProposalItem).filter(AiProposalItem.run_id == rid).delete(
                synchronize_session=False
            )
            db.query(AiProposalBatch).filter(AiProposalBatch.run_id == rid).delete(
                synchronize_session=False
            )
        if run_ids:
            db.query(AiAuditRun).filter(AiAuditRun.id.in_(run_ids)).delete(
                synchronize_session=False
            )
        db.query(Question).filter(Question.bank_id == bank.id).delete(synchronize_session=False)
        db.query(BankSourceVersion).filter(BankSourceVersion.bank_id == bank.id).delete(
            synchronize_session=False
        )
        db.delete(bank)

    if not dataset:
        db.commit()
        return

    db.execute(
        text(
            "DELETE FROM chunk_embeddings WHERE chunk_id IN ("
            " SELECT c.id FROM source_chunks c"
            " JOIN source_document_versions v ON v.id = c.source_version_id"
            " WHERE v.storage_key LIKE :prefix)"
        ),
        {"prefix": f"{STORAGE_MARKER}%"},
    )
    db.execute(
        text(
            "DELETE FROM source_chunks WHERE source_version_id IN ("
            " SELECT id FROM source_document_versions WHERE storage_key LIKE :prefix)"
        ),
        {"prefix": f"{STORAGE_MARKER}%"},
    )
    db.execute(
        text("DELETE FROM source_document_versions WHERE storage_key LIKE :prefix"),
        {"prefix": f"{STORAGE_MARKER}%"},
    )
    db.execute(text("DELETE FROM source_documents WHERE title LIKE :prefix"), {"prefix": f"{DOC_MARKER}%"})
    db.commit()


def seed_dataset(
    db: Session, *, docs: int, chunks_per_doc: int
) -> dict[str, object]:
    """服务端造数：10k 资料 / 100k chunks / halfvec 随机向量池 + HNSW 重建。"""

    # 现有 HNSW 索引 DDL 落盘（迁移 033 与模型侧声明同构，但以库里的实际 DDL 为准）。
    indexes = db.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes"
            " WHERE tablename = 'chunk_embeddings' AND indexdef ILIKE '%hnsw%'"
        )
    ).all()
    hnsw = [(str(r.indexname), str(r.indexdef)) for r in indexes]

    for name, _ddl in hnsw:
        db.execute(text(f"DROP INDEX IF EXISTS {name}"))

    t0 = time.perf_counter()
    db.execute(
        text(
            "INSERT INTO source_documents (title, description)"
            " SELECT :m || ' ' || g, NULL FROM generate_series(1, :n) g"
        ),
        {"m": DOC_MARKER, "n": docs},
    )
    db.execute(
        text(
            "INSERT INTO source_document_versions"
            " (document_id, version_number, original_filename, storage_key, sha256,"
            "  mime_type, byte_size, status, ready_at)"
            " SELECT id, 1, 'cap-' || id || '.txt', :p || 'doc-' || id || '.txt',"
            "        md5('cap' || id), 'text/plain', 1024, 'ready', now()"
            " FROM source_documents WHERE title LIKE :m || ' %'"
        ),
        {"p": STORAGE_MARKER, "m": DOC_MARKER},
    )
    db.execute(
        text(
            "INSERT INTO source_chunks"
            " (source_version_id, ordinal, content, content_hash, locator, char_count)"
            " SELECT v.id, k,"
            "        :m || v.id || ' 的第 ' || k || ' 段：本段描述' ||"
            "        (ARRAY['电磁学','热力学','光学','力学'])[1 + ((v.id + k) % 4)] ||"
            "        ' 实验方法、定律表述与数据分析流程，供容量基线检索测量使用。',"
            "        md5(:m || v.id || ' 的第 ' || k || ' 段'),"
            "        jsonb_build_object('page', k),"
            "        length(:m || v.id || ' 的第 ' || k || ' 段')"
            " FROM source_document_versions v CROSS JOIN generate_series(1, :cpd) k"
            " WHERE v.storage_key LIKE :p || '%'"
        ),
        {"m": DOC_MARKER, "p": STORAGE_MARKER, "cpd": chunks_per_doc},
    )
    seed_seconds = round(time.perf_counter() - t0, 2)

    # 向量池：1000 条随机 halfvec（服务端生成），chunk 按 id 取模复用，
    # 保证 10 万行的距离分布有变化而生成成本可控。
    db.execute(
        text(
            "CREATE TEMP TABLE cap_vec AS"
            " SELECT g, ('[' || array_to_string("
            "   array(SELECT round(random()::numeric, 4) FROM generate_series(1, :dim)), ',')"
            "   || ']')::halfvec AS embedding"
            " FROM generate_series(1, 1000) g"
        ),
        {"dim": EMBEDDING_DIMENSION},
    )
    profile = (
        db.query(EmbeddingProfile).filter(EmbeddingProfile.model_name == PROFILE_NAME).first()
    )
    # 「至多一个 active profile」：先全部摘掉再挂本基线的，同一事务内完成。
    db.execute(text("UPDATE embedding_profiles SET is_active = false"))
    if profile is None:
        profile = EmbeddingProfile(
            provider="llama.cpp",
            model_name=PROFILE_NAME,
            model_fingerprint="cap-baseline",
            dimension=EMBEDDING_DIMENSION,
            distance_metric="cosine",
            query_template="{q}",
            document_template="{d}",
            is_active=True,
        )
        db.add(profile)
        db.flush()
    profile.is_active = True
    db.execute(
        text(
            "INSERT INTO chunk_embeddings (chunk_id, profile_id, text_hash, embedding)"
            " SELECT c.id, :pid, 'cap-baseline', v.embedding"
            " FROM source_chunks c JOIN cap_vec v ON v.g = (c.id % 1000) + 1"
            " WHERE c.source_version_id IN ("
            "  SELECT id FROM source_document_versions WHERE storage_key LIKE :prefix)"
        ),
        {"pid": int(profile.id), "prefix": f"{STORAGE_MARKER}%"},
    )

    t1 = time.perf_counter()
    for _name, ddl in hnsw:
        db.execute(text(ddl))
    hnsw_seconds = round(time.perf_counter() - t1, 2)
    db.execute(text("ANALYZE chunk_embeddings"))
    db.execute(text("ANALYZE source_chunks"))
    db.commit()

    counts = db.execute(
        text(
            "SELECT"
            " (SELECT count(*) FROM source_documents WHERE title LIKE :m || ' %') AS docs,"
            " (SELECT count(*) FROM source_chunks WHERE source_version_id IN ("
            "   SELECT id FROM source_document_versions WHERE storage_key LIKE :p)) AS chunks,"
            " (SELECT count(*) FROM chunk_embeddings) AS embeddings"
        ),
        {"m": DOC_MARKER, "p": f"{STORAGE_MARKER}%"},
    ).first()
    return {
        "documents": int(counts.docs),
        "chunks": int(counts.chunks),
        "embeddings": int(counts.embeddings),
        "profile_id": int(profile.id),
        "profile_dimension": EMBEDDING_DIMENSION,
        "seed_seconds": seed_seconds,
        "hnsw_rebuild_seconds": hnsw_seconds,
    }


def bind_bank(db: Session, *, name: str, version_ids: list[int] | None) -> int:
    bank = QuestionBank(name=name, sort_order=0, is_default=False)
    db.add(bank)
    db.flush()
    if version_ids is not None:
        for vid in version_ids:
            db.add(
                BankSourceVersion(
                    bank_id=int(bank.id), source_version_id=int(vid), is_active=True, priority=0
                )
            )
    db.commit()
    return int(bank.id)


def measure_search(
    db: Session, *, bank_id: int, queries: int
) -> dict[str, dict]:
    """三种模式的 search_ms（AC-AI-14 口径）与 total_ms；stub 模型延迟另记。"""
    out: dict[str, dict] = {}
    for mode in (ai_search.MODE_KEYWORD, ai_search.MODE_SEMANTIC, ai_search.MODE_HYBRID):
        for q in range(3):  # 预热：连接、计划缓存、JIT 等一次性成本不计入样本
            _run_one_search(db, bank_id=bank_id, mode=mode, query_no=-1 - q)
        search_ms: list[float] = []
        total_ms: list[float] = []
        for q in range(queries):
            outcome = _run_one_search(db, bank_id=bank_id, mode=mode, query_no=q)
            if outcome.degraded:
                raise RuntimeError(f"{mode} 检索降级：{outcome.degraded_reason}")
            search_ms.append(outcome.search_ms)
            total_ms.append(outcome.total_ms)
        out[mode] = {"search_ms": stats(search_ms), "total_ms": stats(total_ms)}

    stub = StubEmbeddingServer()
    stub.start()
    embedding_ms: list[float] = []
    try:
        config = EmbeddingConfig(
            base_url=stub.base_url,
            model="capacity-baseline-stub",
            dimension=EMBEDDING_DIMENSION,
            batch_size=4,
            max_concurrent=1,
            timeout_seconds=60,
            enabled=True,
        )
        ai_embedding.embed_query("预热", config=config)
        for q in range(queries):
            _vec, ms = ai_embedding.embed_query(f"容量基线查询 {q}", config=config)
            embedding_ms.append(ms)
    finally:
        stub.stop()
    out["model_latency_stub"] = stats(embedding_ms)
    return out


def _run_one_search(db: Session, *, bank_id: int, mode: str, query_no: int):
    rng = random.Random(10_000 + query_no)
    vector = [rng.uniform(-1.0, 1.0) for _ in range(EMBEDDING_DIMENSION)]
    keywords = CHUNK_KEYWORDS[query_no % len(CHUNK_KEYWORDS)]
    query = f"容量基线 {keywords} 第 {abs(query_no)} 段 实验方法"
    kwargs: dict = {"query_vector": vector} if mode != ai_search.MODE_KEYWORD else {}
    return ai_search.search_bank_sources(
        db, bank_id=bank_id, query=query, mode=mode, limit=5, **kwargs
    )


def measure_q86_batches(
    db: Session, *, batches: int, items_per_batch: int
) -> dict[str, object]:
    """Q86：单 run 累计大量批次后 status/finish 的时延与内存。"""

    if db.get(User, ADMIN_ID) is None:
        db.add(User(id=ADMIN_ID, username=ADMIN_USERNAME, password_hash="x", role="admin"))
        db.commit()
    plaintext = TOKEN_MARKER + uuid.uuid4().hex
    token = McpAccessToken(
        token_prefix=plaintext[:12],
        token_hash=hash_token(plaintext),
        owner_admin_id=ADMIN_ID,
        scope="proposals:write",
        expires_at=None,
    )
    db.add(token)
    db.commit()
    token_id = int(token.id)

    questions: list[Question] = []
    bank_id = 0
    try:
        bank = QuestionBank(
            name=f"{BANK_MARKER} Q86 {uuid.uuid4().hex[:8]}", sort_order=0, is_default=False
        )
        db.add(bank)
        db.flush()
        bank_id = int(bank.id)
        for no in range(1, 5):
            q = Question(
                bank_id=bank_id,
                type="single",
                content=f"容量基线 Q86 占位题 {no}：物理定律相关表述。",
                options={"A": "对", "B": "错"},
                answer="A",
            )
            db.add(q)
            db.flush()
            questions.append(q)
        version_id = db.execute(
            text(
                "SELECT id FROM source_document_versions"
                " WHERE storage_key LIKE :prefix ORDER BY id LIMIT 1"
            ),
            {"prefix": f"{STORAGE_MARKER}%"},
        ).scalar_one()
        db.add(
            BankSourceVersion(
                bank_id=bank_id, source_version_id=int(version_id), is_active=True, priority=0
            )
        )
        db.commit()

        run = ai_audit.start_run(
            db, token_id=token_id, bank_id=bank_id, page_size=4, resume_key=RESUME_KEY
        )
        run_id = int(run["run_id"])
        db.commit()

        # 全量读页（finish 完整性要求快照内现存题目全部确认读取）。
        cursor = 0
        while True:
            page = ai_audit.get_audit_page(db, run_id=run_id, token_id=token_id, cursor=cursor)
            db.commit()
            nxt = page.get("next_cursor")
            if nxt is None:
                break
            cursor = int(nxt)

        hashes = {int(q.id): ai_audit.base_question_hash(q) for q in questions}
        kinds = ("format_fix", "structural_fix", "language_fix")
        t0 = time.perf_counter()
        for b in range(batches):
            items = []
            for i in range(items_per_batch):
                qid = int(questions[(b * items_per_batch + i) % len(questions)].id)
                kind = kinds[(b + i) % len(kinds)]
                items.append(
                    {
                        "question_id": qid,
                        "kind": kind,
                        "idempotency_key": f"cap-{b:04d}-{i:02d}",
                        "summary": f"容量基线候选 批{b} 项{i}",
                        "citations": [],
                        "candidate": {
                            "base_question_hash": hashes[qid],
                            "after": {"content": f"容量基线修正 批{b} 项{i}：表述调整。"},
                        },
                    }
                )
            ai_audit.submit_proposals(
                db,
                run_id=run_id,
                token_id=token_id,
                idempotency_key=f"cap-batch-{b:04d}",
                items=items,
            )
            db.commit()
        submit_seconds = round(time.perf_counter() - t0, 2)

        total = db.execute(
            text("SELECT count(*) FROM ai_proposal_items WHERE run_id = :r"), {"r": run_id}
        ).scalar_one()

        status_lat: list[float] = []
        status_peak_mb: list[float] = []
        rss_before = _rss_mb()
        rss_max_delta = 0.0
        for _ in range(STATUS_ITERATIONS):
            tracemalloc.start()
            t = time.perf_counter()
            ai_audit.audit_status(db, run_id=run_id, token_id=token_id)
            status_lat.append((time.perf_counter() - t) * 1000)
            _cur, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            status_peak_mb.append(peak / (1024 * 1024))
            rss_max_delta = max(rss_max_delta, _rss_mb() - rss_before)
        db.commit()

        status = ai_audit.audit_status(db, run_id=run_id, token_id=token_id)
        t = time.perf_counter()
        done = ai_audit.finish_run(
            db, run_id=run_id, token_id=token_id, cursor=status["confirmed_cursor"]
        )
        finish_ms = (time.perf_counter() - t) * 1000
        db.commit()

        return {
            "batches": batches,
            "items_per_batch": items_per_batch,
            "candidates": int(total),
            "submit_seconds": submit_seconds,
            "status": {
                **stats(status_lat),
                "tracemalloc_peak_mb_max": round(max(status_peak_mb), 3),
                "rss_delta_mb_max": round(rss_max_delta, 3),
            },
            "finish": {
                "latency_ms": round(finish_ms, 3),
                "status": done.get("status"),
                "candidate_count": done.get("candidate_count"),
                "is_partial": done.get("is_partial"),
            },
        }
    finally:
        # run 与候选留给 purge 统一清理；这里只保证不悬挂事务。
        db.rollback()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-dir", type=Path, default=None)
    parser.add_argument("--docs", type=int, default=10_000)
    parser.add_argument("--chunks-per-doc", type=int, default=10)
    parser.add_argument("--queries", type=int, default=50)
    parser.add_argument("--batches", type=int, default=200)
    parser.add_argument("--items-per-batch", type=int, default=5)
    parser.add_argument("--skip-seed", action="store_true", help="复用库内已有基线数据集")
    parser.add_argument("--seed-only", action="store_true", help="只造数并保留（配合 EXPLAIN 诊断），跑完不测不清")
    parser.add_argument("--keep-data", action="store_true", help="跑完不清理基线数据")
    args = parser.parse_args()

    archive_dir = args.archive_dir or Path(tempfile.mkdtemp(prefix="ai-capacity-"))
    archive_dir.mkdir(parents=True, exist_ok=True)

    check_database_target(os.environ.get("DATABASE_URL", ""))
    engine = create_engine(os.environ["DATABASE_URL"])

    evidence: dict[str, object] = {}
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, ok, detail))
        print(
            f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""),
            flush=True,
        )

    previous_active_id: int | None = None
    try:
        with Session(engine) as db:
            pg_version = db.execute(text("SELECT version()")).scalar_one()
            evidence["pg_version"] = pg_version

            prev = db.execute(
                text("SELECT id FROM embedding_profiles WHERE is_active = true")
            ).first()
            previous_active_id = int(prev.id) if prev is not None else None

            purge_baseline(db, dataset=not args.skip_seed)

            if args.skip_seed:
                existing = db.execute(
                    text(
                        "SELECT count(*) FROM source_documents WHERE title LIKE :m || ' %'"
                    ),
                    {"m": DOC_MARKER},
                ).scalar_one()
                if int(existing) == 0:
                    print("库内没有基线数据集，--skip-seed 不可用", flush=True)
                    return 3
                profile = (
                    db.query(EmbeddingProfile)
                    .filter(EmbeddingProfile.model_name == PROFILE_NAME)
                    .one()
                )
                db.execute(text("UPDATE embedding_profiles SET is_active = false"))
                profile.is_active = True
                db.commit()
                dataset = {
                    "documents": int(existing),
                    "profile_id": int(profile.id),
                    "profile_dimension": EMBEDDING_DIMENSION,
                    "note": "skip-seed：复用上一轮数据集",
                }
            else:
                dataset = seed_dataset(db, docs=args.docs, chunks_per_doc=args.chunks_per_doc)
            evidence["dataset"] = dataset
            print(
                f"数据集就绪：资料 {dataset['documents']}，chunks 见报告，"
                f"HNSW 重建 {dataset.get('hnsw_rebuild_seconds', '?')}s",
                flush=True,
            )

            version_ids = [
                int(v)
                for (v,) in db.execute(
                    text(
                        "SELECT id FROM source_document_versions"
                        " WHERE storage_key LIKE :prefix ORDER BY id"
                    ),
                    {"prefix": f"{STORAGE_MARKER}%"},
                ).all()
            ]
            if args.seed_only:
                print(
                    f"--seed-only：数据集与 HNSW 已就绪并保留（资料 {dataset.get('documents', '?')}，"
                    f"绑定版本 {len(version_ids)}）。请手动 EXPLAIN 后自行 purge。",
                    flush=True,
                )
                return 0
            search_bank_id = bind_bank(
                db, name=f"{BANK_MARKER} 检索 {uuid.uuid4().hex[:8]}", version_ids=version_ids
            )

            search_stats = measure_search(db, bank_id=search_bank_id, queries=args.queries)
            evidence["search"] = search_stats
            for mode in (ai_search.MODE_KEYWORD, ai_search.MODE_SEMANTIC, ai_search.MODE_HYBRID):
                s = search_stats[mode]["search_ms"]
                print(
                    f"search_ms[{mode}] P50={s['p50']} P95={s['p95']} "
                    f"P99={s['p99']} max={s['max']} (n={s['n']})",
                    flush=True,
                )
            stub_stats = search_stats["model_latency_stub"]
            print(
                f"模型延迟（stub 下界）P50={stub_stats['p50']}ms P95={stub_stats['p95']}ms "
                f"max={stub_stats['max']}ms (n={stub_stats['n']})",
                flush=True,
            )

            semantic_p95 = float(search_stats[ai_search.MODE_SEMANTIC]["search_ms"]["p95"])
            check(
                "AC-AI-14 数据库向量检索 P95 < 500ms（semantic search_ms）",
                semantic_p95 < 500,
                f"P95={semantic_p95}ms",
            )

            q86 = measure_q86_batches(
                db, batches=args.batches, items_per_batch=args.items_per_batch
            )
            evidence["q86_batches"] = q86
            st = q86["status"]
            print(
                f"Q86 status（{q86['candidates']} 候选）P50={st['p50']}ms "
                f"P95={st['p95']}ms max={st['max']}ms "
                f"tracemalloc峰值≤{st['tracemalloc_peak_mb_max']}MB",
                flush=True,
            )
            fin = q86["finish"]
            print(
                f"Q86 finish latency={fin['latency_ms']}ms status={fin['status']} "
                f"candidate_count={fin['candidate_count']}",
                flush=True,
            )
            check(
                "Q86 大批次 status/finish 均为单条聚合路径且完成",
                fin.get("status") == "completed"
                and int(fin.get("candidate_count") or 0) == q86["candidates"],
                f"candidates={q86['candidates']} finish={fin['status']}",
            )

            evidence["results"] = [{"name": n, "ok": ok, "detail": d} for n, ok, d in results]
            (archive_dir / "capacity-report.json").write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8",
            )
            ok_all = all(ok for _, ok, _ in results)
            print(
                f"=== AI CAPACITY BASELINE {'PASSED' if ok_all else 'FAILED'}"
                f"（{sum(1 for _, ok, _ in results if ok)}/{len(results)} 项，报告 "
                f"{archive_dir / 'capacity-report.json'}） ===",
                flush=True,
            )
            return 0 if ok_all else 3
    finally:
        # 清理：默认恢复库内状态（--keep-data / --seed-only 保留数据供复核与诊断；
        # --skip-seed 时数据集非本轮产物，一并保留）。
        if not (args.keep_data or args.seed_only):
            with Session(engine) as db:
                purge_baseline(db, dataset=not args.skip_seed)
                if previous_active_id is not None:
                    db.execute(text("UPDATE embedding_profiles SET is_active = false"))
                    db.execute(
                        text("UPDATE embedding_profiles SET is_active = true WHERE id = :i"),
                        {"i": previous_active_id},
                    )
                else:
                    db.execute(
                        text(
                            "UPDATE embedding_profiles SET is_active = false"
                            " WHERE model_name = :n"
                        ),
                        {"n": PROFILE_NAME},
                    )
                db.commit()


if __name__ == "__main__":
    raise SystemExit(main())
