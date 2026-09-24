#!/usr/bin/env python3
"""AC-AI-08 双 worker 全链路故障注入演练（`AiMcpIntegration.md` §5.6；Progress §9.9）。

在**隔离测试库**上把真实 worker 进程（`app.ai_worker` 常驻轮询 + 独立心跳线程）
与完整业务链（上传建档 → 抽取 → 自动排索引 → 向量落库）合成一次演练，
注入故障并逐项判定：

- **J1 全链路**：健康资料的版本走到 ready，chunk 全量拿到向量（chunk_embeddings
  数 == chunk 数，`(chunk_id, profile_id)` 唯一约束兜底"恰好一次"）。
- **J2 击杀接管**：worker-a 在任务执行中被 SIGSTOP 冻结（心跳随之停止）→
  心跳拨过期 → worker-b 重领并跑完；冻结点若恰好持行锁，则 SIGKILL 释放后
  再回收 —— 两种情况都必须收敛为"恰好一次成功"，业务行精确。
- **J3 失败隔离**：无文本 PDF 的任务由 worker 带码判定失败
  （SOURCE_TEXT_NOT_FOUND，Q53 口径），不拖垮 worker 循环，后续任务照常成功。
- **J4 心跳监护**：存活 worker 跑长索引（桩 embedding 服务人为延迟）期间
  `heartbeat_at` 持续前进（supervise_heartbeat 在真进程里工作），任务不被重领。
- **J5 双 worker 并发**：两个 worker 同时消费，全部恰好一次成功，
  `locked_by` 出现 ≥2 个不同 worker。

embedding 用**本地桩 HTTP 服务**（`{base_url}/embeddings`，OpenAI 形状，
确定性 2560 维向量）：真实 worker + 真实 HTTP 客户端 + 真实维度契约，
只替换模型本身。检索腿（keyword/semantic/hybrid 的范围判定）由 AC-AI-11
的自动化测试覆盖，不在本演练裁决范围。

用法（经 wrapper，见 `scripts/ai_fullchain_drill.sh`）：

    DATABASE_URL=<隔离库> SECRET_KEY=… ADMIN_PASSWORD=… \
        backend/.venv/bin/python scripts/ai_fullchain_drill.py

前提：隔离库已完成 `alembic upgrade head`（wrapper 负责）；生产库零接触。
"""

from __future__ import annotations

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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.services import ai_indexing  # noqa: E402
from app.services import source_documents as sources  # noqa: E402
from app.services.ai_jobs import enqueue  # noqa: E402
from tests.ai.fixtures import build_pdf  # noqa: E402

#: 心跳拨过期用的间隔（> HEARTBEAT_STALE_SECONDS=300，见 ai_jobs.py）。
_FORCE_STALE_SQL = "UPDATE ai_jobs SET heartbeat_at = now() - interval '400 seconds' WHERE status = 'running'"

TERMINAL = ("succeeded", "failed")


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

            def do_POST(self) -> None:  # noqa: N802 - http.server 命名
                length = int(self.headers.get("Content-Length", "0"))
                try:
                    payload = json.loads(self.rfile.read(length))
                    texts = [str(t) for t in payload["input"]]
                except Exception:  # noqa: BLE001 - 协议错误直接 400
                    self.send_response(400)
                    self.end_headers()
                    return
                outer._hold.wait(timeout=120)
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
    def __init__(self) -> None:
        self.engine = create_engine(os.environ["DATABASE_URL"])
        self.results: list[tuple[str, bool, str]] = []
        self.workers: dict[str, subprocess.Popen] = {}
        self.worker_logs: dict[str, Path] = {}
        self.tmp = Path(tempfile.mkdtemp(prefix="ai-fullchain-"))
        self.root = self.tmp / "storage"
        self.root.mkdir(parents=True)
        self.stub = StubEmbeddingServer()
        self.profile_id: int | None = None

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

    # -- 业务入口（与 API 同一层的服务函数）--------------------------------
    def upload(self, title: str, marker: str, pages: int) -> tuple[int, int]:
        body = build_pdf([[f"{marker} line {i} "] * 3 for i in range(pages)])
        with Session(self.engine) as db:
            document, ingest = sources.create_document_with_version(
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

        with Session(self.engine) as db:
            document, ingest = sources.create_document_with_version(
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
        with Session(self.engine) as db:
            profile = ai_indexing.create_profile(
                db, model_name="stub", model_fingerprint="fullchain-v1"
            )
            profile_id = int(profile.id)
            ai_indexing.activate_profile(db, profile_id)
            db.commit()
        self.profile_id = profile_id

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

    def force_stale(self) -> None:
        with Session(self.engine) as db:
            db.execute(text(_FORCE_STALE_SQL))
            db.commit()

    def wait_all_terminal(self, timeout: float, desc: str) -> None:
        self.wait_until(desc, lambda: self.active_count() == 0, timeout)

    def assert_version_indexed(self, version_id: int, name: str) -> bool:
        info = self.version_info(version_id)
        chunks = self.chunk_count(version_id)
        vectors = self.vector_count(version_id)
        ok = (
            info["status"] == "ready"
            and chunks > 0
            and vectors == chunks
        )
        return self.check(
            name,
            ok,
            f"status={info['status']} chunks={chunks} vectors={vectors}",
        )

    # -- 阶段 --------------------------------------------------------------
    def phase1_kill_and_takeover(self) -> None:
        print("== 阶段 1：worker 冻结/击杀 + 接管（J1/J2/J3） ==", flush=True)
        self.stub.set_delay(0.5)  # 索引阶段必然 >0.5s，冻结窗口必然可捕获
        va, ja = self.upload("演练资料A", "fullchain-a", pages=8)
        vb_bad, jb_bad = self.upload_textless("演练资料无文本", "fullchain-bad")
        vb, jb = self.upload("演练资料B", "fullchain-b", pages=4)

        self.start_worker("drill-worker-a", poll=0.2)
        # 冻结窗口：worker-a 领到任何一条任务（running）就 SIGSTOP。
        running = self.wait_until(
            "worker-a 领到首条任务（running）",
            lambda: self.running_job_of("drill-worker-a"),
            timeout=60,
            interval=0.005,
        )
        frozen_id = int(running["id"])
        frozen_type = str(running["job_type"])
        frozen_target = int(running["target_id"])
        self.workers["drill-worker-a"].send_signal(signal.SIGSTOP)
        print(f"    已 SIGSTOP worker-a；冻结任务 id={frozen_id} type={frozen_type}", flush=True)

        self.force_stale()  # 心跳随冻结停摆 → 立即构成可回收候选
        self.start_worker("drill-worker-b", poll=0.2)
        self.wait_all_terminal(300, "阶段 1 全部任务终态")

        # 冻结点若恰好持有行锁，B 的 SKIP LOCKED 会跳过它 —— 此时击杀 A 释放
        # 锁，再拨一次过期，B（仍在轮询）把它回收重跑。两种情况都必须收敛。
        if self.job_info(frozen_id)["status"] not in TERMINAL:
            print("    冻结任务仍 running（冻结点持有行锁）→ SIGKILL a 后二次回收", flush=True)
            self.stop_worker("drill-worker-a", force=True)
            time.sleep(1.0)  # 等后端发现连接断开、回滚
            self.force_stale()
            self.wait_all_terminal(120, "二次回收后全部任务终态")
        self.stop_worker("drill-worker-a", force=True)

        # J1 全链路
        self.assert_version_indexed(va, "J1 资料A：ready + 向量全覆盖")
        self.assert_version_indexed(vb, "J1 资料B：ready + 向量全覆盖")
        # J2 接管恰好一次
        info = self.job_info(frozen_id)
        self.check(
            "J2 冻结任务由 worker-b 接管并成功",
            info["status"] == "succeeded" and info["locked_by"] == "drill-worker-b",
            f"status={info['status']} locked_by={info['locked_by']}",
        )
        if frozen_type == "extract":
            chunks = self.chunk_count(frozen_target)
            job_total = int(info["total_units"])
            self.check(
                "J2 接管重跑业务行精确（无重复 chunk）",
                chunks == job_total and chunks > 0,
                f"chunks={chunks} total_units={job_total}",
            )
        else:
            chunks = self.chunk_count(frozen_target)
            vectors = self.vector_count(frozen_target)
            self.check(
                "J2 接管重跑向量恰好一次（(chunk,profile) 唯一）",
                vectors == chunks and chunks > 0,
                f"chunks={chunks} vectors={vectors}",
            )
        # J3 失败隔离（无文本 PDF：worker 期 SOURCE_TEXT_NOT_FOUND，失败后重试额度耗尽终态失败）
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

    def phase2_heartbeat_supervision(self) -> None:
        print("== 阶段 2：长索引期间的心跳监护（J4） ==", flush=True)
        # 单 worker 独占：先停掉阶段 1 的 b，排除竞争。
        self.stop_worker("drill-worker-b")
        self.stub.hold()  # 挂起所有 embedding 请求，制造确定的"索引进行中"窗口
        vc, jc = self.upload("演练资料C", "fullchain-c", pages=16)
        self.start_worker("drill-worker-c", poll=0.2)
        # 注意：extract 成功后同一 worker 循环会立刻领取 index 并把版本置
        # 'indexing' —— "ready" 只是毫秒级中间态，不能拿来当等待条件；
        # 直接等 index 任务出现并进入 running（第一个 embed 请求被桩挂住）。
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
        try:
            self.phase1_kill_and_takeover()
            self.phase2_heartbeat_supervision()
            self.phase3_two_workers()
        except BaseException:
            # 失败/异常时保留现场（worker 日志在 tmp 里），别让排障两手空空。
            print(f"!!! 演练未通过：worker 日志与现场保留在 {self.tmp}", flush=True)
            raise
        finally:
            for worker_id in list(self.workers):
                self.stop_worker(worker_id, force=True)
            self.stub.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)  # 只有全过才清理现场

        failed = [name for name, ok, _ in self.results if not ok]
        print("== 演练结果 ==", flush=True)
        for name, ok, detail in self.results:
            print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)
        if failed:
            print(f"=== DRILL FAILED（{len(failed)} 项未过） ===", flush=True)
            return 1
        print("=== DRILL PASSED ===", flush=True)
        return 0


def main() -> int:
    for name in ("DATABASE_URL", "SECRET_KEY", "ADMIN_PASSWORD"):
        if not os.environ.get(name):
            print(f"缺少环境变量 {name}（应由 wrapper 提供）", file=sys.stderr)
            return 2
    drill = FullChainDrill()
    return drill.run()


if __name__ == "__main__":
    raise SystemExit(main())
