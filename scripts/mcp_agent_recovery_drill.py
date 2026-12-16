#!/usr/bin/env python3
"""AC-AI-36 专项实测：**自主恢复**的真实 Agent（区别于预设 RPC 序列的 harness）。

与 `mcp_agent_live_test.py` T11（预设步骤 + 一次断线）不同，本脚本实现的
客户端是一个**自主决策循环**的 Agent：

1. `tools/list` **自发现**工具面（不内置 RPC 序列表）；
2. 运行循环完全由**服务端状态驱动**：每轮先 `get_audit_status` 读运行
   状态与确认游标，再决定取页 / 重取 / 收尾 —— 断线后它恢复的唯一依据
   就是 audit status 和 cursor（AC-AI-36 的字面要求）；
3. 候选提交用**确定性条目幂等键**（`resume_key 主题 + question_id + kind`
   的哈希）：无论断线重发多少次，服务端唯一索引 + 重放语义保证候选不重复；
4. 演练注入**两次**真实传输层断线（发送后不读响应即断开，与 T11 同款）：
   一次打在取页上、一次打在候选提交上 —— 提交侧断线后 Agent 重发同一
   批次，靠重放语义证明"不重复提交候选"。

结束时的判定不只看响应：直接对隔离库做 **DB 级去重核对**
（`ai_proposal_items` 里同 run 的 (question_id, kind) 不得有第二行）。

种子数据与隔离安全：与 harness 同款 —— 绑定全链路演练产物「演练资料A」
（找不到时拒绝并提示先跑 `ai_fullchain_drill.sh`）；只清理脚本自有数据
（属主管理员 `mcp-recovery-admin` + 令牌前缀 `mcp_recover_` + 题库名前缀）。

用法：
    DATABASE_URL=<隔离库> SECRET_KEY=… ADMIN_PASSWORD=… \
        backend/.venv/bin/python scripts/mcp_agent_recovery_drill.py \
        [--archive-dir <目录>] [--port 18100]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from tests.ai.guard import check_database_target  # noqa: E402

ADMIN_ID = 9902
ADMIN_USERNAME = "mcp-recovery-admin"
TOKEN_MARKER = "mcp_recover_"
BANK_NAME_PREFIX = "自主恢复演练题库"
DOC_TITLE = "演练资料A"
RESUME_KEY = "recovery-agent-r1"
PAGE_SIZE = 2
#: 每种断线注入的次数（取页 1 次 + 提交 1 次 = 2 次真实断线）。
PAGE_DROP_AT_PAGE = 2
SUBMIT_DROP_AT_PAGE = 3


class StubEmbeddingServer:
    """与演练同款的确定性 2560 维桩（OpenAI 形状 /embeddings）。"""

    def __init__(self, dimension: int = 2560) -> None:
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
                data = [{"index": i, "embedding": outer.vector(t)} for i, t in enumerate(texts)]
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


def post_json(url: str, body: dict, token: str | None = None, timeout: float = 30.0) -> tuple[int, dict | None]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, None


def rpc(method: str, params: dict | None = None, request_id: int = 1) -> dict:
    body: dict = {"jsonrpc": "2.0", "method": method, "id": request_id}
    if params is not None:
        body["params"] = params
    return body


def purge_script_owned(db, *, bank_name_prefix: str) -> None:
    """只清脚本自有数据（与 harness 同款的双条件/前缀认领）。"""

    from app.models.ai_audit import AiAuditRun, AiProposalBatch, AiProposalCitation, AiProposalItem
    from app.models.bank_source_version import BankSourceVersion
    from app.models.mcp_token import McpAccessToken, McpAuditEvent
    from app.models.question import Question
    from app.models.question_bank import QuestionBank
    from app.models.user import User

    admins = db.query(User).filter(User.username == ADMIN_USERNAME).all()
    admin_ids = [int(a.id) for a in admins]
    if admin_ids:
        tokens = (
            db.query(McpAccessToken)
            .filter(
                McpAccessToken.owner_admin_id.in_(admin_ids),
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

    for bank in db.query(QuestionBank).filter(QuestionBank.name.like(f"{bank_name_prefix}%")).all():
        run_ids = [int(r) for (r,) in db.query(AiAuditRun.id).filter(AiAuditRun.bank_id == bank.id).all()]
        if run_ids:
            db.query(AiProposalCitation).filter(
                AiProposalCitation.item_id.in_(
                    db.query(AiProposalItem.id).filter(AiProposalItem.run_id.in_(run_ids))
                )
            ).delete(synchronize_session=False)
            db.query(AiProposalItem).filter(AiProposalItem.run_id.in_(run_ids)).delete(
                synchronize_session=False
            )
            db.query(AiProposalBatch).filter(AiProposalBatch.run_id.in_(run_ids)).delete(
                synchronize_session=False
            )
            db.query(AiAuditRun).filter(AiAuditRun.id.in_(run_ids)).delete(synchronize_session=False)
        db.query(Question).filter(Question.bank_id == bank.id).delete(synchronize_session=False)
        db.query(BankSourceVersion).filter(BankSourceVersion.bank_id == bank.id).delete(
            synchronize_session=False
        )
        db.delete(bank)
    db.commit()


class RecoveryAgent:
    """自主决策循环的真实 HTTP 客户端 —— 本脚本的被测对象。"""

    REQUIRED_TOOLS = {
        "start_bank_audit",
        "get_audit_page",
        "get_audit_status",
        "submit_audit_proposals",
        "finish_bank_audit",
    }

    def __init__(self, port: int, token: str) -> None:
        self.port = port
        self.token = token
        self.request_id = 100
        self.trace: list[dict] = []
        self.submitted_keys: set[str] = set()
        self.recoveries = 0
        self.page_drops = 0
        self.submit_drops = 0
        self.replayed_after_reconnect = 0

    # -- 传输层 ------------------------------------------------------------
    def _next_id(self) -> int:
        self.request_id += 1
        return self.request_id

    def call(self, name: str, arguments: dict) -> dict:
        """正常调用（每次新连接）。返回结构化载荷；工具级错误也原样返回。"""
        status_code, body = post_json(
            f"http://127.0.0.1:{self.port}/mcp",
            rpc("tools/call", {"name": name, "arguments": arguments}, self._next_id()),
            token=self.token,
        )
        if status_code != 200 or body is None:
            raise ConnectionError(f"{name}: http={status_code}")
        payload = (((body.get("result", {}) or {}).get("content", [{}])[0]).get("text"))
        parsed = json.loads(payload) if isinstance(payload, str) else {}
        if parsed.get("isError") or parsed.get("error"):
            raise RuntimeError(f"{name} 工具错误: {json.dumps(parsed, ensure_ascii=False)[:300]}")
        return parsed

    def call_and_drop(self, name: str, arguments: dict) -> None:
        """发送后不读响应立即断开 —— 模拟「服务端已提交、客户端失联」。"""
        body = rpc("tools/call", {"name": name, "arguments": arguments}, self._next_id())
        payload = json.dumps(body).encode()
        request = (
            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
            f"Authorization: Bearer {self.token}\r\n"
            "Content-Type: application/json\r\nAccept: application/json\r\n"
            f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n"
        ).encode() + payload
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(request)
            time.sleep(0.5)  # 让服务端执行并提交；响应不读 —— 客户端失联。

    # -- 自主循环 ------------------------------------------------------------
    def discover_tools(self) -> set[str]:
        status_code, body = post_json(
            f"http://127.0.0.1:{self.port}/mcp",
            rpc("tools/list", {}, self._next_id()),
            token=self.token,
        )
        if status_code != 200 or body is None:
            raise ConnectionError(f"tools/list http={status_code}")
        tools = body.get("result", {}).get("tools", [])
        return {t.get("name", "") for t in tools}

    def start(self, bank_id: int) -> int:
        out = self.call(
            "start_bank_audit", {"bank_id": bank_id, "resume_key": RESUME_KEY, "page_size": PAGE_SIZE}
        )
        self.trace.append({"event": "start", "run_id": out.get("run_id"), "resumed": out.get("resumed")})
        return int(out["run_id"])

    def item_key(self, question_id: int, kind: str) -> str:
        """确定性条目幂等键：断线重发 N 次也只会落一行（AC-AI-28 兜底）。"""
        raw = f"{RESUME_KEY}:{question_id}:{kind}"
        return "rcv-" + hashlib.sha256(raw.encode()).hexdigest()[:24]

    def submit_format_fix(
        self, run_id: int, question_id: int, content: str, base_hash: str
    ) -> dict:
        key = self.item_key(question_id, "format_fix")
        item = {
            "question_id": question_id,
            "kind": "format_fix",
            "idempotency_key": key,
            "summary": "自主恢复演练：格式修正候选",
            "citations": [],
            "candidate": {
                # 修改类候选必须携带读取时的 base_question_hash（AC-AI-24
                # 两层同源校验），否则服务端按 BASE_HASH_REQUIRED 逐项拒绝。
                "base_question_hash": base_hash,
                "after": {"content": content.rstrip() + "（自主恢复演练修正）"},
            },
        }
        out = self.call(
            "submit_audit_proposals",
            {"run_id": run_id, "idempotency_key": f"batch-{key}", "items": [item]},
        )
        self.submitted_keys.add(key)
        # replayed 在批次层（_batch_result 顶层），不在逐项 results 里。
        if out.get("replayed"):
            self.replayed_after_reconnect += 1
        # 逐项结果留痕：rejected/duplicate 也要在 trace 里可见，避免静默失败。
        for result in out.get("results", []):
            self.trace.append(
                {
                    "event": "submit_result",
                    "question_id": question_id,
                    "status": result.get("status"),
                    "batch_replayed": bool(out.get("replayed")),
                    **(
                        {"errors": result.get("errors")}
                        if result.get("errors")
                        else {}
                    ),
                }
            )
        return out

    def run_audit(self, bank_id: int) -> dict:
        """状态驱动的自主审计循环 —— 断线后从 status + cursor 恢复。

        恢复的关键认知（与 T11 一致）：客户端**重发自己最后成功处理到的
        游标**，服务端幂等重放同一页（redelivered=true）—— 丢响应的那页
        不会丢给客户端；已确认更深进度只影响 status 的显示，不是续跑起点。
        """

        run_id = self.start(bank_id)
        delivered_set: set[int] = set()
        page_no = 0
        cursor = 0
        while True:
            # 每轮先读状态：运行被关闭/过期就停（不预设步数）。
            status = self.call("get_audit_status", {"run_id": run_id})
            if status.get("status") != "running":
                break
            page_no += 1
            page = None
            try:
                if page_no == PAGE_DROP_AT_PAGE:
                    # 断线注入 1：取页请求已发出（服务端会确认推进），
                    # 客户端永远收不到响应。
                    self.call_and_drop("get_audit_page", {"run_id": run_id, "cursor": cursor})
                    self.page_drops += 1
                    raise ConnectionError("injected: page response lost")
                page = self.call(
                    "get_audit_page", {"run_id": run_id, "cursor": cursor, "limit": PAGE_SIZE}
                )
                for index, q in enumerate(page.get("items", [])):
                    if page_no == SUBMIT_DROP_AT_PAGE and index == 0:
                        # 断线注入 2：本页第一笔候选提交已落库（服务端
                        # 幂等键兜底），客户端不知道结果就失联。
                        self.call_and_drop("submit_audit_proposals", self._submit_args(run_id, q))
                        self.submit_drops += 1
                        raise ConnectionError("injected: submit response lost")
            except ConnectionError as exc:
                # —— 自主恢复：唯一依据是 audit status 与自己已知的游标 ——
                self.recoveries += 1
                self.trace.append(
                    {"event": "disconnected", "page_no": page_no, "cursor": cursor, "reason": str(exc)}
                )
                recovered_status = None
                for _ in range(50):
                    try:
                        recovered_status = self.call("get_audit_status", {"run_id": run_id})
                        break
                    except ConnectionError:
                        time.sleep(0.2)
                if recovered_status is None:
                    raise RuntimeError("恢复失败：status 不可达") from exc
                self.trace.append(
                    {
                        "event": "recovered",
                        "resumed_cursor": cursor,
                        "server_confirmed": recovered_status.get("confirmed_cursor"),
                    }
                )
                # 从客户端已知的发送游标重取 —— 服务端幂等重放同一页。
                page = self.call(
                    "get_audit_page", {"run_id": run_id, "cursor": cursor, "limit": PAGE_SIZE}
                )
                if page.get("redelivered"):
                    self.trace.append({"event": "redelivered", "cursor": cursor})
            for q in page.get("items", []):
                delivered_set.add(int(q["question_id"]))
                self.submit_format_fix(
                    run_id,
                    int(q["question_id"]),
                    str(q.get("content", "")),
                    str(q.get("base_question_hash", "")),
                )
            next_cursor = page.get("next_cursor")
            if next_cursor is None:
                break
            cursor = int(next_cursor)
        final = self.call("get_audit_status", {"run_id": run_id})
        done = self.call(
            "finish_bank_audit", {"run_id": run_id, "cursor": final.get("confirmed_cursor")}
        )
        self.trace.append(
            {"event": "finished", "status": done.get("status"), "checked": done.get("checked_count")}
        )
        return {
            "run_id": run_id,
            "delivered": sorted(delivered_set),
            "finish": done,
            "recoveries": self.recoveries,
            "page_drops": self.page_drops,
            "submit_drops": self.submit_drops,
            "replayed_after_reconnect": self.replayed_after_reconnect,
        }

    def _submit_args(self, run_id: int, question: dict) -> dict:
        key = self.item_key(int(question["question_id"]), "format_fix")
        item = {
            "question_id": int(question["question_id"]),
            "kind": "format_fix",
            "idempotency_key": key,
            "summary": "自主恢复演练：格式修正候选",
            "citations": [],
            "candidate": {
                "base_question_hash": str(question.get("base_question_hash", "")),
                "after": {"content": str(question.get("content", "")).rstrip() + "（自主恢复演练修正）"},
            },
        }
        return {"run_id": run_id, "idempotency_key": f"batch-{key}", "items": [item]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-dir", type=Path, default=None)
    parser.add_argument("--port", type=int, default=18100)
    args = parser.parse_args()

    archive_dir = args.archive_dir or Path(tempfile.mkdtemp(prefix="mcp-recovery-"))
    archive_dir.mkdir(parents=True, exist_ok=True)

    # 隔离安全（Q72 同款）：任何连接前强制校验目标库。
    check_database_target(os.environ.get("DATABASE_URL", ""))

    engine = create_engine(os.environ["DATABASE_URL"])
    stub = StubEmbeddingServer()
    stub.start()
    token = ""
    bank_id = 0
    evidence: dict = {}

    # -- 种子 ----------------------------------------------------------------
    import uuid

    from app.models.bank_source_version import BankSourceVersion
    from app.models.mcp_token import McpAccessToken, hash_token
    from app.models.question import Question
    from app.models.question_bank import QuestionBank
    from app.models.user import User

    with Session(engine) as db:
        row = db.execute(
            text(
                "SELECT sdv.id FROM source_documents sd "
                "JOIN source_document_versions sdv ON sdv.document_id = sd.id "
                "WHERE sd.title = :t AND sdv.status = 'ready' ORDER BY sdv.id LIMIT 1"
            ),
            {"t": DOC_TITLE},
        ).first()
        if row is None:
            print(f"找不到演练产物（title={DOC_TITLE!r} 的 ready 版本）。"
                  "请先跑 `bash scripts/ai_fullchain_drill.sh`。", flush=True)
            return 3
        version_id = int(row.id)
        purge_script_owned(db, bank_name_prefix=BANK_NAME_PREFIX)
        if db.get(User, ADMIN_ID) is None:
            db.add(User(id=ADMIN_ID, username=ADMIN_USERNAME, password_hash="x", role="admin"))
            db.flush()
        bank = QuestionBank(name=f"{BANK_NAME_PREFIX} {uuid.uuid4().hex[:8]}", sort_order=0, is_default=False)
        db.add(bank)
        db.flush()
        bank_id = int(bank.id)
        # 8 道题 + page_size=2 ⇒ 4 页：PAGE_DROP_AT_PAGE=2 与
        # SUBMIT_DROP_AT_PAGE=3 两处断线注入都有真实落点。
        for no in range(1, 9):
            db.add(
                Question(
                    bank_id=bank_id,
                    type="single" if no % 2 else "judge",
                    content=f"自主恢复演练占位题 {no}：物理定律相关表述。",
                    options={"A": "对", "B": "错"} if no % 2 else None,
                    answer="A" if no % 2 else "对",
                )
            )
        db.add(
            BankSourceVersion(bank_id=bank_id, source_version_id=version_id, is_active=True, priority=0)
        )
        plaintext = TOKEN_MARKER + uuid.uuid4().hex
        db.add(
            McpAccessToken(
                token_prefix=plaintext[:12],
                token_hash=hash_token(plaintext),
                owner_admin_id=ADMIN_ID,
                scope="proposals:write",
                expires_at=None,
            )
        )
        db.commit()
        token = plaintext
    print(f"种子完成：题库 {bank_id}（8 题，page_size={PAGE_SIZE}）绑定版本 {version_id}", flush=True)

    # -- uvicorn ---------------------------------------------------------------
    tmp = Path(tempfile.mkdtemp(prefix="mcp-recovery-uvicorn-"))
    env = dict(os.environ)
    env.update(
        {
            "MCP_ENABLED": "true",
            "AI_SOURCE_ENABLED": "true",
            "AI_EMBEDDING_ENABLED": "true",
            "EMBEDDING_BASE_URL": stub.base_url,
            "EMBEDDING_DIMENSION": "2560",
            "EMBEDDING_BATCH_SIZE": "4",
            "EMBEDDING_TIMEOUT_SECONDS": "60",
        }
    )
    log_file = (tmp / "uvicorn.log").open("wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(args.port)],
        cwd=BACKEND, env=env, stdout=log_file, stderr=subprocess.STDOUT,
    )
    try:
        ready = False
        for _ in range(60):
            code, _body = post_json(
                f"http://127.0.0.1:{args.port}/mcp",
                rpc("tools/list", {}, 1),
                token=token,
                timeout=3,
            )
            if code in (200, 401, 403):
                ready = True
                break
            time.sleep(0.5)
        if not ready:
            print("uvicorn 未在超时内就绪，见", tmp / "uvicorn.log", flush=True)
            return 3

        results: list[tuple[str, bool, str]] = []

        def check(name: str, ok: bool, detail: str = "") -> None:
            results.append((name, ok, detail))
            print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""), flush=True)

        agent = RecoveryAgent(args.port, token)
        # J1 工具自发现（AC-AI-36 的"自主"前提：不内置 RPC 序列）。
        discovered = agent.discover_tools()
        missing = agent.REQUIRED_TOOLS - discovered
        check(
            "J1 工具面自发现（tools/list 含审计工具集）",
            not missing,
            f"发现 {len(discovered)} 个工具；缺失 {sorted(missing) if missing else '无'}",
        )
        if missing:
            evidence["discovered"] = sorted(discovered)
            evidence["results"] = [(n, ok, d) for n, ok, d in results]
            (archive_dir / "recovery-report.json").write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
            )
            return 3

        outcome = agent.run_audit(bank_id)
        evidence.update({k: v for k, v in outcome.items() if k != "finish"})
        evidence["trace"] = agent.trace
        evidence["finish"] = outcome["finish"]

        check(
            "J2 两次真实断线注入（取页 + 提交各一）",
            outcome["page_drops"] == 1 and outcome["submit_drops"] == 1,
            f"page_drops={outcome['page_drops']} submit_drops={outcome['submit_drops']}",
        )
        check(
            "J3 断线后自主恢复（status + cursor 驱动，恢复次数≥2）",
            outcome["recoveries"] >= 2,
            f"recoveries={outcome['recoveries']}",
        )
        check(
            "J4 恢复后重取为幂等重放（redelivered + 提交重放≥1）",
            outcome["replayed_after_reconnect"] >= 1 and any(
                t.get("event") == "redelivered" for t in agent.trace
            ),
            f"replayed_after_reconnect={outcome['replayed_after_reconnect']}",
        )
        done = outcome["finish"]
        check(
            "J5 收尾完整（checked == 交付数，非 partial）",
            done.get("status") == "completed"
            and done.get("checked_count") == len(outcome["delivered"])
            and done.get("is_partial") is False,
            f"status={done.get('status')} checked={done.get('checked_count')} "
            f"delivered={len(outcome['delivered'])}",
        )

        # J6 DB 级去重核对：同 run 的 (question_id, kind) 不得有第二行。
        run_id = outcome["run_id"]
        with Session(engine) as db:
            rows = db.execute(
                text(
                    "SELECT question_id, kind, count(*) AS n FROM ai_proposal_items"
                    " WHERE run_id = :r GROUP BY question_id, kind HAVING count(*) > 1"
                ),
                {"r": run_id},
            ).all()
            total = db.execute(
                text("SELECT count(*) FROM ai_proposal_items WHERE run_id = :r"), {"r": run_id}
            ).scalar_one()
        check(
            "J6 DB 级无重复候选（(question_id, kind) 唯一）",
            not rows and int(total) == len(outcome["delivered"]),
            f"重复组={len(rows)} 总候选={int(total)} 交付题数={len(outcome['delivered'])}",
        )

        evidence["results"] = [{"name": n, "ok": ok, "detail": d} for n, ok, d in results]
        (archive_dir / "recovery-report.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
        ok_all = all(ok for _, ok, _ in results)
        print(
            f"=== MCP AGENT RECOVERY DRILL {'PASSED' if ok_all else 'FAILED'}"
            f"（{sum(1 for _, ok, _ in results if ok)}/{len(results)} 项，报告 "
            f"{archive_dir / 'recovery-report.json'}） ===",
            flush=True,
        )
        return 0 if ok_all else 3
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_file.close()
        stub.stop()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
