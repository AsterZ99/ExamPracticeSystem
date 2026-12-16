#!/usr/bin/env python3
"""AC-AI-08 双 worker 全链路故障注入演练（`AiMcpIntegration.md` §5.6；Progress §3.24/§3.26）。

在**隔离测试库**上把真实 worker 进程（`app.ai_worker` 常驻轮询 + 独立心跳线程）
与完整业务链（上传建档 → 抽取 → 自动排索引 → 向量落库）合成一次演练。

隔离安全（第六轮审计 Q72）：入口在建立**任何连接**之前强制校验
`DATABASE_URL` 必须是隔离测试库（回环地址 + 精确库名 + 生产库名黑名单，
复用 `tests/ai/guard.check_database_target`），临时存储根必须通过
`check_storage_root`；校验不过直接退出，零连接零写入。`force_stale`
只改写**本轮冻结的那个 job**，不做全表 UPDATE。

故障注入分两条**确定性**演练（第六轮审计 Q73，不依赖 SIGSTOP 时机随机命中）：

- **非持锁冻结**：worker 停在 embedding 调用里（桩服务挂起请求）——该窗口
  不持有任务行锁（Q70 的持锁核验在 embed 之后）→ 拨过期立即生效 →
  另一 worker 重领跑完。
- **持锁冻结**：driver 先以独立会话**真实领取**任务并提交（等价于冻结
  worker 已提交的 claim），再用第二条连接 `FOR UPDATE` 持住该行——等价于
  冻结在 `assert_leased(lock=True)` 窗口的 worker。此时带 `lock_timeout`
  的拨过期必须被锁阻塞（锁保护证据），释放锁（= worker 死亡）后拨过期
  成功、接管者收尾。

判定（判定失败时**保留现场**，worker 日志拷贝进归档目录；第六轮审计 Q74）：

- **J1 全链路**：健康资料版本 `ready`，chunk 全量拿到向量。
- **J2a 非持锁冻结接管**：冻结在 embed 的任务被接管至 `succeeded`，业务行精确。
- **J2b 持锁冻结恢复**：持锁期间拨过期被锁阻塞；释放后接管者收尾，业务行精确。
- **J3 失败隔离**：无文本 PDF 由 worker 判定 `SOURCE_TEXT_NOT_FOUND`，不拖垮循环。
- **J4 心跳监护**：长索引（桩延迟）期间 `heartbeat_at` 前进、任务不被重领。
- **J5 双 worker 并发**：全部恰好一次成功，`locked_by` 出现 ≥2 个 worker。

embedding 是本地桩（OpenAI 形状、确定性 2560 维）：真实 worker + 真实 HTTP
客户端 + 真实维度契约，只替换模型本身。检索腿由 AC-AI-11 的自动化测试覆盖。

用法（经 wrapper，见 `scripts/ai_fullchain_drill.sh`）：

    DATABASE_URL=<隔离库> SECRET_KEY=… ADMIN_PASSWORD=… \
        backend/.venv/bin/python scripts/ai_fullchain_drill.py \
        [--archive-dir <归档目录>]

前提：隔离库已完成 `alembic upgrade head`（wrapper 负责）；生产库零接触。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

#: 心跳拨过期用的间隔（> HEARTBEAT_STALE_SECONDS=300，见 ai_jobs.py）。
_FORCE_STALE_SQL = (
    "UPDATE ai_jobs SET heartbeat_at = now() - interval '400 seconds' "
    "WHERE id = :id AND status = 'running'"
)

#: 持锁冻结分支：拨过期允许被锁阻塞的时长（超时即"锁保护"证据）。
_LOCK_TIMEOUT_SECONDS = 2

TERMINAL = ("succeeded", "failed")


def validate_target(database_url: str | None) -> list[str]:
    """Q72：在任何连接建立之前校验目标身份。返回拒绝理由列表。

    注意：app/guard 全部**惰性导入** —— 本模块被负向用例在默认 SQLite
    车道加载时，不触发 Settings 校验，也不建立任何连接。
    """

    from tests.ai.guard import check_database_target

    return check_database_target(database_url or "")


def validate_storage_root(candidate: Path) -> list[str]:
    from app.core.config import settings
    from tests.ai.guard import check_storage_root

    return check_storage_root(candidate, production_root=settings.SOURCE_STORAGE_ROOT)


# --------------------------------------------------------------------- 桩服务
class StubEmbeddingServer:
    """本地 OpenAI 形状 `/embeddings` 桩：确定性向量 + 可控延迟/挂起。"""

    def __init__(self, dimension: int = 2560) -> None:
        self.dimension = dimension
        self._delay = 0.0
        self._hold = threading.Event()
        self._hold.set()  # set = 不挂起
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:  # 静音
                pass

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                try:
                    payload = json.loads(self.rfile.read(length))
                    texts = [str(t) for t in payload["input"]]
                except Exception:  # noqa: BLE001 - 协议错误直接 400
                    self.send_response(400)
                    self.end_headers()
                    return
                outer._hold.wait(timeout=180)
                with outer._lock:
                    delay = outer._delay
                if delay > 0:
                    time.sleep(delay)
                data = [
                    {"index": i, "embedding": outer.vector(t)}
                    for i, t in enumerate(texts)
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
        self._thread = threading.Thread(
            target=self.httpd.serve_forever, name="stub-embedding", daemon=True
        )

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

    def set_delay(self, delay: float) -> None:
        with self._lock:
            self._delay = delay

    def hold(self) -> None:
        self._hold.clear()

    def release(self) -> None:
        self._hold.set()

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.release()
        self.httpd.shutdown()


# --------------------------------------------------------------------- 演练器
class FullChainDrill:
    def __init__(self, archive_dir: Path | None = None) -> None:
        self.archive_dir = archive_dir
        self.engine = create_engine(os.environ["DATABASE_URL"])
        self.results: list[tuple[str, bool, str]] = []
        self.workers: dict[str, subprocess.Popen] = {}
        self.worker_logs: dict[str, Path] = {}
        self.tmp = Path(tempfile.mkdtemp(prefix="ai-fullchain-"))
        self.root = self.tmp / "storage"
        self.root.mkdir(parents=True)
        self.stub = StubEmbeddingServer()

    # -- 基础设施 ---------------------------------------------------------
    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.results.append((name, ok, detail))
        mark = "PASS" if ok else "FAIL"
        print(f"[{mark}] {name}" + (f" —— {detail}" if detail else ""), flush=True)
        return ok

    def _one(self, sql: str, **params):
        with Session(self.engine) as db:
            return db.execute(text(sql), params).one()

    def _scalar(self, sql: str, **params):
        with Session(self.engine) as db:
            return db.execute(text(sql), params).scalar_one()

    def _all(self, sql: str, **params):
        with Session(self.engine) as db:
            return db.execute(text(sql), params).all()

    def wait_until(self, desc: str, predicate, timeout: float, interval: float = 0.25):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            last = predicate()
            if last:
                return last
            time.sleep(interval)
        raise TimeoutError(f"等待超时（{timeout}s）：{desc}；最后观测={last!r}")

    # -- worker 进程 ------------------------------------------------------
    def start_worker(self, worker_id: str, poll: float = 0.4) -> None:
        log_path = self.tmp / f"worker-{worker_id}.log"
        log_file = log_path.open("wb")
        env = dict(os.environ)
        env.update(
            {
                "SOURCE_STORAGE_ROOT": str(self.root),
                "AI_EMBEDDING_ENABLED": "true",
                "EMBEDDING_BASE_URL": self.stub.base_url,
                "EMBEDDING_DIMENSION": "2560",
                "EMBEDDING_BATCH_SIZE": "4",
                "EMBEDDING_TIMEOUT_SECONDS": "120",
            }
        )
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "app.ai_worker",
                "--poll-interval",
                str(poll),
                "--worker-id",
                worker_id,
            ],
            cwd=str(BACKEND),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        self.workers[worker_id] = proc
        self.worker_logs[worker_id] = log_path
        print(f"    worker 启动：{worker_id} (pid={proc.pid})", flush=True)

    def stop_worker(self, worker_id: str, force: bool = False) -> None:
        proc = self.workers.pop(worker_id, None)
        if proc is None:
            return
        if force:
            proc.send_signal(signal.SIGKILL)
        else:
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=10)

    def preserve_logs(self) -> None:
        """Q74：把 worker 日志拷进归档目录（若提供），并打印现场位置。"""

        if self.archive_dir is not None:
            try:
                self.archive_dir.mkdir(parents=True, exist_ok=True)
                for log_path in self.worker_logs.values():
                    if log_path.exists():
                        shutil.copy2(log_path, self.archive_dir / log_path.name)
            except OSError as exc:  # 归档失败不影响失败报告本身
                print(f"    (worker 日志归档失败：{exc})", flush=True)
        print(f"    现场（worker 日志/临时文件）保留在 {self.tmp}", flush=True)

    # -- 业务入口（与 API 同一层的服务函数）--------------------------------
    def upload(self, title: str, marker: str, pages: int) -> tuple[int, int]:
        from app.services import source_documents as sources
        from app.services.ai_jobs import enqueue
        from tests.ai.fixtures import build_pdf

        body = build_pdf([[f"{marker} line {i} "] * 3 for i in range(pages)])
        with Session(self.engine) as db:
            _document, ingest = sources.create_document_with_version(
                db,
                title=title,
                filename=f"{marker}.pdf",
                raw=body,
                declared_content_type="application/pdf",
                storage_root=str(self.root),
            )
            job = enqueue(db, job_type="extract", target_id=int(ingest.version.id))
            db.commit()
            return int(ingest.version.id), int(job.id)

    def upload_textless(self, title: str, marker: str) -> tuple[int, int]:
        """结构合法但无文本的 PDF：上传期探针放行，判定落在任务上（Q53）。"""

        from app.services import source_documents as sources
        from app.services.ai_jobs import enqueue
        from tests.ai.fixtures import build_pdf

        with Session(self.engine) as db:
            _document, ingest = sources.create_document_with_version(
                db,
                title=title,
                filename=f"{marker}.pdf",
                raw=build_pdf([[]]),
                declared_content_type="application/pdf",
                storage_root=str(self.root),
            )
            job = enqueue(db, job_type="extract", target_id=int(ingest.version.id))
            db.commit()
            return int(ingest.version.id), int(job.id)

    def setup_profile(self) -> None:
        from app.services import ai_indexing

        with Session(self.engine) as db:
            profile = ai_indexing.create_profile(
                db, model_name="stub", model_fingerprint="fullchain-v1"
            )
            profile_id = int(profile.id)
            ai_indexing.activate_profile(db, profile_id)
            db.commit()
        return profile_id

    # -- 观测 -------------------------------------------------------------
    def job_info(self, job_id: int) -> dict:
        row = self._one(
            "SELECT id, job_type, status, locked_by, total_units, target_id "
            "FROM ai_jobs WHERE id = :id",
            id=job_id,
        )
        return dict(row._mapping)

    def active_count(self) -> int:
        return int(
            self._scalar(
                "SELECT count(*) FROM ai_jobs WHERE status IN ('queued', 'running')"
            )
        )

    def running_job_of(self, worker_id: str) -> dict | None:
        rows = self._all(
            "SELECT id, job_type, target_id FROM ai_jobs "
            "WHERE status = 'running' AND locked_by = :w ORDER BY id LIMIT 1",
            w=worker_id,
        )
        return dict(rows[0]._mapping) if rows else None

    def version_info(self, version_id: int) -> dict:
        row = self._one(
            "SELECT status, error_code FROM source_document_versions WHERE id = :id",
            id=version_id,
        )
        return dict(row._mapping)

    def chunk_count(self, version_id: int) -> int:
        return int(
            self._scalar(
                "SELECT count(*) FROM source_chunks WHERE source_version_id = :v",
                v=version_id,
            )
        )

    def vector_count(self, version_id: int) -> int:
        return int(
            self._scalar(
                "SELECT count(*) FROM chunk_embeddings ce "
                "JOIN source_chunks sc ON sc.id = ce.chunk_id "
                "WHERE sc.source_version_id = :v",
                v=version_id,
            )
        )

    def force_stale(self, job_id: int, *, lock_timeout: float | None = None) -> None:
        """只拨本条任务的心跳（Q72：不做全表 UPDATE）。

        `lock_timeout`：给语句设置 `lock_timeout`；持锁冻结分支用它证明
        "拨过期被任务行锁阻塞"（超时抛异常）。
        """

        with Session(self.engine) as db:
            if lock_timeout is not None:
                db.execute(
                    text(f"SET LOCAL lock_timeout = '{int(lock_timeout)}s'")
                )
            db.execute(text(_FORCE_STALE_SQL), {"id": int(job_id)})
            db.commit()

    def wait_all_terminal(self, timeout: float, desc: str) -> None:
        self.wait_until(desc, lambda: self.active_count() == 0, timeout)

    def assert_version_indexed(self, version_id: int, name: str) -> bool:
        info = self.version_info(version_id)
        chunks = self.chunk_count(version_id)
        vectors = self.vector_count(version_id)
        ok = info["status"] == "ready" and chunks > 0 and vectors == chunks
        return self.check(
            name,
            ok,
            f"status={info['status']} chunks={chunks} vectors={vectors}",
        )

    # -- 阶段 1a：非持锁冻结 + 接管（确定性：冻结在 embed 调用里）----------
    def phase1a_unlocked_freeze(self) -> tuple[int, int, int]:
        print("== 阶段 1a：非持锁冻结（embed 调用中）+ 接管（J1/J2a/J3） ==", flush=True)
        # 桩服务挂起所有 embedding 请求 → worker-a 必然停在 embed 里（不持行锁）。
        self.stub.hold()
        va, _ja = self.upload("演练资料A", "fullchain-a", pages=8)
        self.start_worker("drill-worker-a", poll=0.2)
        index_row = self.wait_until(
            "资料A 的 index 任务进入 running（首个 embed 请求被桩挂起）",
            lambda: (
                dict(rows[0]._mapping)
                if (
                    rows := self._all(
                        "SELECT id, status FROM ai_jobs "
                        "WHERE target_id = :v AND job_type = 'index' "
                        "AND status = 'running' LIMIT 1",
                        v=va,
                    )
                )
                else None
            ),
            timeout=120,
        )
        frozen_id = int(index_row["id"])
        self.workers["drill-worker-a"].send_signal(signal.SIGSTOP)
        print(f"    已 SIGSTOP worker-a；冻结任务 id={frozen_id}（embed 调用中）", flush=True)

        # 冻结在 embed 里不持任务行锁：带 lock_timeout 的拨过期必须立即成功 ——
        # 若这里超时说明冻结点意外持锁，演练判 FAIL（Q73：两分支可区分）。
        try:
            self.force_stale(frozen_id, lock_timeout=_LOCK_TIMEOUT_SECONDS)
            unlocked = True
        except Exception as exc:  # noqa: BLE001 - lock_timeout 超时会走到这里
            unlocked = False
            print(f"    (拨过期被锁阻塞：{exc})", flush=True)
        self.check(
            "J2a 冻结点不持任务行锁（拨过期未被阻塞）",
            unlocked,
            f"job={frozen_id}",
        )

        vb_bad, jb_bad = self.upload_textless("演练资料无文本", "fullchain-bad")
        vb, _jb = self.upload("演练资料B", "fullchain-b", pages=4)
        self.start_worker("drill-worker-b", poll=0.2)
        # 接管者已领取被冻结任务（重跑 embed），放行桩请求让它跑完。
        self.stub.set_delay(0.3)
        self.stub.release()
        self.wait_all_terminal(300, "阶段 1a 全部任务终态")
        self.stop_worker("drill-worker-a", force=True)

        # J1 全链路
        self.assert_version_indexed(va, "J1 资料A：ready + 向量全覆盖")
        self.assert_version_indexed(vb, "J1 资料B：ready + 向量全覆盖")
        # J2a 接管恰好一次
        info = self.job_info(frozen_id)
        self.check(
            "J2a 非持锁冻结任务由 worker-b 接管并成功",
            info["status"] == "succeeded" and info["locked_by"] == "drill-worker-b",
            f"status={info['status']} locked_by={info['locked_by']}",
        )
        chunks = self.chunk_count(va)
        vectors = self.vector_count(va)
        self.check(
            "J2a 接管重跑向量恰好一次（(chunk,profile) 唯一）",
            vectors == chunks and chunks > 0,
            f"chunks={chunks} vectors={vectors}",
        )
        # J3 失败隔离（无文本 PDF：worker 期 SOURCE_TEXT_NOT_FOUND，重试耗尽终态失败）
        bad = self.version_info(vb_bad)
        bad_job = self.job_info(jb_bad)
        self.check(
            "J3 无文本资料带码失败且不影响后续任务",
            bad["status"] == "failed"
            and bad["error_code"] == "SOURCE_TEXT_NOT_FOUND"
            and bad_job["status"] == "failed"
            and self.version_info(vb)["status"] == "ready",
            f"bad: status={bad['status']} code={bad['error_code']}；"
            f"job={bad_job['status']}；资料B={self.version_info(vb)['status']}",
        )
        return frozen_id, va, vb

    # -- 阶段 1b：持锁冻结 + 恢复（确定性：driver 持行锁模拟冻结窗口）------
    def phase1b_locked_freeze(self) -> None:
        print("== 阶段 1b：持锁冻结 + 恢复（J2b） ==", flush=True)
        from app.services.ai_jobs import claim_next

        # b（阶段 1a 启动）继续在岗；队列此刻为空。为杜绝竞态（upload 后
        # b 抢先领走、driver 领空），先 SIGSTOP 暂停 b，等 driver 领取并
        # 持锁后再 SIGCONT 恢复 —— 时序完全确定。
        proc_b = self.workers["drill-worker-b"]
        proc_b.send_signal(signal.SIGSTOP)
        vd, jd = self.upload("演练资料锁", "fullchain-lock", pages=4)
        # driver 会话 1：**真实领取**这条任务并提交 —— 等价于"冻结 worker 已
        # 提交的 claim"（任务 running、心跳新鲜、租约在握）。
        with Session(self.engine) as db:
            claimed = claim_next(db, worker_id="drill-worker-a")
            assert claimed is not None and int(claimed.id) == jd, (
                f"最老候选应是本条任务：claimed={claimed.id if claimed else None} 期望={jd}"
            )
            db.commit()  # claim 落库；此后 driver 用另一条连接模拟持锁窗口
        # driver 会话 2：FOR UPDATE 持住任务行 —— 等价于冻结在
        # `assert_leased(lock=True)` 窗口的 worker（业务事务开着、锁不放）。
        locker = self.engine.connect()
        locker.execute(
            text("SELECT id FROM ai_jobs WHERE id = :id FOR UPDATE"), {"id": jd}
        )
        proc_b.send_signal(signal.SIGCONT)  # b 复岗：轮询但 SKIP LOCKED 跳过该行
        print(f"    已持住任务行锁：job={jd}（模拟冻结在持锁窗口的 worker）", flush=True)
        try:
            # 持锁期间拨过期：必须被锁阻塞到 lock_timeout —— 锁保护的直接证据。
            blocked = False
            started = time.time()
            try:
                self.force_stale(jd, lock_timeout=_LOCK_TIMEOUT_SECONDS)
            except Exception as exc:  # noqa: BLE001 - lock_timeout 超时即证据
                blocked = True
                print(f"    (拨过期被行锁阻塞 {time.time() - started:.1f}s：{exc})", flush=True)
            elapsed = time.time() - started
            still_running = self.job_info(jd)
            self.check(
                "J2b 持锁冻结期间拨过期被任务行锁阻塞、任务不被触碰",
                blocked and still_running["status"] == "running",
                f"blocked={blocked} elapsed={elapsed:.1f}s "
                f"status={still_running['status']} locked_by={still_running['locked_by']}",
            )
        finally:
            # 释放锁 = 模拟冻结 worker 死亡（业务事务回滚；claim 已提交，
            # 任务保持 running、心跳停在 claim 时刻）。
            locker.close()
        self.force_stale(jd)  # 锁已释放，拨过期成功
        self.wait_all_terminal(120, "阶段 1b 全部任务终态")
        info = self.job_info(jd)
        self.check(
            "J2b 锁释放后由 worker-b 接管并成功",
            info["status"] == "succeeded" and info["locked_by"] == "drill-worker-b",
            f"status={info['status']} locked_by={info['locked_by']}",
        )
        chunks = self.chunk_count(vd)
        self.check(
            "J2b 接管重跑业务行精确（无重复 chunk）",
            chunks == int(info["total_units"]) and chunks > 0,
            f"chunks={chunks} total_units={info['total_units']}",
        )

    # -- 阶段 2：长索引期间的心跳监护（J4） --------------------------------
    def phase2_heartbeat_supervision(self) -> None:
        print("== 阶段 2：长索引期间的心跳监护（J4） ==", flush=True)
        # 单 worker 独占：先停掉阶段 1 的 b，排除竞争。
        self.stop_worker("drill-worker-b")
        self.stub.hold()
        vc, _jc = self.upload("演练资料C", "fullchain-c", pages=16)
        self.start_worker("drill-worker-c", poll=0.2)
        index_row = self.wait_until(
            "资料C 的 index 任务出现",
            lambda: (
                dict(rows[0]._mapping)
                if (
                    rows := self._all(
                        "SELECT id, status FROM ai_jobs "
                        "WHERE target_id = :v AND job_type = 'index' "
                        "ORDER BY id DESC LIMIT 1",
                        v=vc,
                    )
                )
                else None
            ),
            timeout=120,
        )
        index_id = int(index_row["id"])
        self.wait_until(
            "索引任务进入 running（请求被桩服务挂起）",
            lambda: self.job_info(index_id)["status"] == "running",
            timeout=60,
        )
        chunks = self.chunk_count(vc)  # extract 阶段落库，此时已定
        # 放行，并让剩余请求各睡一段，使索引总时长跨过 30s 心跳间隔。
        requests = max(1, -(-chunks // 4))
        self.stub.set_delay(max(1.0, 45.0 / requests))
        self.stub.release()
        hb1 = self._scalar(
            "SELECT heartbeat_at FROM ai_jobs WHERE id = :id", id=index_id
        )
        hb2 = self.wait_until(
            "心跳前进（supervise_heartbeat 在真进程刷新）",
            lambda: (
                hb
                if (
                    hb := self._scalar(
                        "SELECT heartbeat_at FROM ai_jobs WHERE id = :id", id=index_id
                    )
                )
                and hb > hb1
                else None
            ),
            timeout=75,
            interval=1.0,
        )
        locked = self.job_info(index_id)["locked_by"]
        self.check(
            "J4 心跳在长任务期间前进且任务不被重领",
            bool(hb2 and hb2 > hb1 and locked == "drill-worker-c"),
            f"hb1={hb1} hb2={hb2} locked_by={locked}",
        )
        self.wait_all_terminal(300, "阶段 2 全部任务终态")
        info = self.job_info(index_id)
        self.check(
            "J4 长索引最终成功且向量全覆盖",
            info["status"] == "succeeded"
            and self.version_info(vc)["status"] == "ready"
            and self.vector_count(vc) == chunks,
            f"job={info['status']} chunks={chunks} vectors={self.vector_count(vc)}",
        )
        self.stub.set_delay(0.0)
        self.stop_worker("drill-worker-c")

    # -- 阶段 3：双 worker 并发消费（J5） ----------------------------------
    def phase3_two_workers(self) -> None:
        print("== 阶段 3：双 worker 并发消费（J5） ==", flush=True)
        vd, jd = self.upload("演练资料D", "fullchain-d", pages=4)
        ve, je = self.upload("演练资料E", "fullchain-e", pages=4)
        self.start_worker("drill-worker-d", poll=0.2)
        self.start_worker("drill-worker-e", poll=0.2)
        self.wait_all_terminal(180, "阶段 3 全部任务终态")
        jobs = [self.job_info(j) for j in (jd, je)]
        jobs += [
            self.job_info(int(row.id))
            for row in self._all(
                "SELECT id FROM ai_jobs WHERE target_id IN (:vd, :ve) AND job_type = 'index'",
                vd=vd,
                ve=ve,
            )
        ]
        all_ok = all(j["status"] == "succeeded" for j in jobs)
        distinct = {j["locked_by"] for j in jobs}
        self.check(
            "J5 双 worker 并发全部恰好一次成功（≥2 个 worker 分担）",
            all_ok and len(distinct) >= 2,
            f"jobs={[ (j['job_type'], j['status'], j['locked_by']) for j in jobs ]}",
        )
        self.assert_version_indexed(vd, "J5 资料D：ready + 向量全覆盖")
        self.assert_version_indexed(ve, "J5 资料E：ready + 向量全覆盖")
        self.stop_worker("drill-worker-d")
        self.stop_worker("drill-worker-e")

    # -- 主流程 ------------------------------------------------------------
    def run(self) -> int:
        print("== 前置：profile 登记 + 激活；桩 embedding 服务就绪 ==", flush=True)
        print(f"    storage root: {self.root}", flush=True)
        self.stub.start()
        self.setup_profile()
        aborted = False
        try:
            self.phase1a_unlocked_freeze()
            self.phase1b_locked_freeze()
            self.phase2_heartbeat_supervision()
            self.phase3_two_workers()
        except BaseException:  # noqa: BLE001 - 演练顶层兜底：任何异常都要留现场
            aborted = True
            traceback.print_exc()  # 现场要保留，异常原因也要立刻可见
        finally:
            for worker_id in list(self.workers):
                self.stop_worker(worker_id, force=True)
            self.stub.stop()

        failed = [name for name, ok, _ in self.results if not ok]
        # Q74：先汇总全部判定，再决定是否清理现场 —— FAIL/异常一律保留，
        # 并把 worker 日志拷进归档目录。
        if failed or aborted:
            self.preserve_logs()
            print("== 演练结果 ==", flush=True)
            for name, ok, detail in self.results:
                print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)
            print(f"=== DRILL FAILED（{len(failed)} 项未过） ===", flush=True)
            return 1
        shutil.rmtree(self.tmp, ignore_errors=True)  # 全部通过才清理现场
        print("== 演练结果 ==", flush=True)
        for name, ok, detail in self.results:
            print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)
        print("=== DRILL PASSED ===", flush=True)
        return 0


def main(argv: list[str] | None = None) -> int:
    for name in ("DATABASE_URL", "SECRET_KEY", "ADMIN_PASSWORD"):
        if not os.environ.get(name):
            print(f"缺少环境变量 {name}（应由 wrapper 提供）", file=sys.stderr)
            return 2
    # Q72：在建立任何连接、启动任何 worker 之前校验目标身份。
    problems = validate_target(os.environ.get("DATABASE_URL"))
    if problems:
        for problem in problems:
            print(f"拒绝启动（非隔离测试库目标）：{problem}", file=sys.stderr)
        return 3
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--archive-dir",
        default=None,
        help="判定失败时把 worker 日志拷贝到该目录（wrapper 传入归档路径）",
    )
    args = parser.parse_args(argv)
    archive_dir = Path(args.archive_dir) if args.archive_dir else None
    drill = FullChainDrill(archive_dir=archive_dir)
    root_problems = validate_storage_root(drill.root)
    if root_problems:
        for problem in root_problems:
            print(f"拒绝启动（存储根不是合法测试根）：{problem}", file=sys.stderr)
        return 3
    return drill.run()


if __name__ == "__main__":
    raise SystemExit(main())
