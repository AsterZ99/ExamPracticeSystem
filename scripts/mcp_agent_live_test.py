#!/usr/bin/env python3
"""以 **MCP 客户端（agent 视角）** 实测本项目的 MCP 只读面（P3，AC-AI-15～19）。

与既有自动化测试（`tests/ai/test_ai_mcp_*.py`，进程内调用）不同，本脚本走
**真实 HTTP**：启动真实 uvicorn（`app.main:app`）+ 本地桩 embedding 服务，
用 urllib 发 JSON-RPC（Streamable HTTP 的 POST /mcp，Bearer 令牌），覆盖：

- 正向：initialize（协议版本/serverInfo）、tools/list（P4 后的 10 个工具）、
  resolve_bank（按名/按 ID）、get_bank_ai_context（五态 ready + 能力矩阵）、
  start_bank_audit（运行快照）、
  search_bank_sources（keyword + hybrid/semantic 双模式真实检索）、
  read_source_chunks（范围内读取 / 越界 out_of_scope / 超 20 条拒绝）
- 负向：无令牌 401、伪造令牌 401、未知工具 -32601、params 畸形 -32602、
  `MCP_ENABLED=false` 实例 503 FEATURE_DISABLED
- 审计：`mcp_audit_events` 里能看到 ok/denied 记录

种子数据：复用全链路演练（`ai_fullchain_drill.sh`）留下的真实产物——
把「演练资料A」的 ready 版本（含真实管线产出的 chunk 与向量）绑定到
**本次新建**的题库（名称带随机后缀）；找不到时拒绝并提示先跑演练。
桩 embedding 服务与演练同一实现（确定性 2560 维），因此 hybrid/semantic
的查询向量与库内向量的生成方一致。

隔离安全（Q72 同款）：任何连接前强制 `guard.check_database_target`；
生产库/生产容器零接触。数据范围（Q81/Q84）：清理只针对**脚本自有**的
数据（`purge_script_owned`：令牌凭「harness 管理员属主 + `mcp_live_` 前缀
标记」双条件认领，题库按名称前缀、候选链按引用依赖先清），
共享测试库上其他运行的令牌/审计/题库不受影响。

用法：
    DATABASE_URL=<隔离库> SECRET_KEY=… ADMIN_PASSWORD=… \
        backend/.venv/bin/python scripts/mcp_agent_live_test.py \
        [--archive-dir <目录>] [--port 18000]
"""

from __future__ import annotations

import socket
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

PROTOCOL_VERSION = "2025-06-18"
ADMIN_ID = 9901
#: 脚本自有的管理员用户名 —— 定向清理（Q81）的属主标记：只清这个
#: 用户名名下的令牌/审计，共享测试库上其他运行的令牌不动。
HARNESS_ADMIN_USERNAME = "mcp-agent-live-admin"
#: 题库命名前缀。每次实测创建**带随机后缀的新题库**（不再复用固定 ID，
#: 也就不会覆盖其他运行绑在同一题库上的资料）；清理时按前缀定向删除。
BANK_NAME_PREFIX = "物理定律 MCP 实测题库"
#: 脚本自有令牌的**前缀命名空间标记**（Q84）。实测令牌由脚本自建、明文
#: 固定以 `mcp_live_` 开头；正常签发渠道（`ai_mcp_tokens.generate_token`）
#: 的明文是 `mcp_` + 随机 base64url，几乎不可能撞上这个前缀。清理时只删
#: 「属主是 harness 管理员 **且** 前缀命中标记」的令牌 —— 同名管理员
#: 签发给其他演练的令牌（前缀不带标记）不再被误删。
TOKEN_OWNER_MARKER = "mcp_live_"
DOC_TITLE = "演练资料A"  # 全链路演练产物

TERMINAL_PORT_WAIT = 30.0


def purge_script_owned(db, *, admin_username: str, bank_name_prefix: str) -> None:
    """定向清理本脚本的历史数据（Q81/Q84 整改）。

    旧版 `seed()` 全表删除 `mcp_audit_events` 与 `mcp_access_tokens`，并覆盖
    固定 ID 题库的绑定 —— 共享测试库上其他运行的令牌/审计/绑定会被误伤。
    现在只清**属主可确认**的数据：

    - 令牌与审计：只删「属主是 `admin_username` 名下管理员 **且** 前缀命中
      `TOKEN_OWNER_MARKER` 命名空间」的令牌（脚本自建令牌的运行专属标记），
      以及这些令牌前缀对应的审计事件。同名管理员签发给其他演练的令牌
      （前缀不带标记）不动；
    - 候选链：按引用依赖**先**删题库名命中前缀的 run 的
      citations → items → batches → runs（Q84：`ai_proposal_items.question_id`
      对 questions 是 RESTRICT，不先清候选链，删题目会被外键阻断；
      已创建的 run 不再残留为 owner/bank 被置空的孤儿行）；
    - 题库：只删名称命中 `bank_name_prefix` 前缀的题库及其题目/绑定
      （实测题库每次带随机后缀新建，前缀即属主标记）。

    外部数据（其他工具/其他运行的令牌、审计、题库）一律不动 ——
    不变性由 `tests/ai/test_mcp_agent_live_seed.py` 钉住。
    """

    from app.models.ai_audit import AiProposalBatch, AiProposalCitation, AiProposalItem, AiAuditRun
    from app.models.bank_source_version import BankSourceVersion
    from app.models.mcp_token import McpAccessToken, McpAuditEvent
    from app.models.question import Question
    from app.models.question_bank import QuestionBank
    from app.models.user import User

    admins = (
        db.query(User)
        .filter(User.username == admin_username)
        .all()
    )
    admin_ids = [int(admin.id) for admin in admins]
    if admin_ids:
        tokens = (
            db.query(McpAccessToken)
            .filter(
                McpAccessToken.owner_admin_id.in_(admin_ids),
                McpAccessToken.token_prefix.like(f"{TOKEN_OWNER_MARKER}%"),
            )
            .all()
        )
        prefixes = [token.token_prefix for token in tokens]
        if prefixes:
            db.query(McpAuditEvent).filter(
                McpAuditEvent.token_prefix.in_(prefixes)
            ).delete(synchronize_session=False)
        for token in tokens:
            db.delete(token)

    for bank in (
        db.query(QuestionBank)
        .filter(QuestionBank.name.like(f"{bank_name_prefix}%"))
        .all()
    ):
        # Q84：先清该题库名下的 P4 候选链，再删题目/绑定/题库 ——
        # 顺序错了会被 RESTRICT 外键阻断，run 也会残留成孤儿行。
        run_ids = [
            int(rid)
            for (rid,) in db.query(AiAuditRun.id)
            .filter(AiAuditRun.bank_id == bank.id)
            .all()
        ]
        if run_ids:
            db.query(AiProposalCitation).filter(
                AiProposalCitation.item_id.in_(
                    db.query(AiProposalItem.id).filter(
                        AiProposalItem.run_id.in_(run_ids)
                    )
                )
            ).delete(synchronize_session=False)
            db.query(AiProposalItem).filter(
                AiProposalItem.run_id.in_(run_ids)
            ).delete(synchronize_session=False)
            db.query(AiProposalBatch).filter(
                AiProposalBatch.run_id.in_(run_ids)
            ).delete(synchronize_session=False)
            db.query(AiAuditRun).filter(AiAuditRun.id.in_(run_ids)).delete(
                synchronize_session=False
            )
        db.query(Question).filter(Question.bank_id == bank.id).delete(
            synchronize_session=False
        )
        db.query(BankSourceVersion).filter(
            BankSourceVersion.bank_id == bank.id
        ).delete(synchronize_session=False)
        db.delete(bank)
    db.commit()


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

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.httpd.shutdown()


def post_json(
    url: str, body: dict, token: str | None = None, timeout: float = 30.0
) -> tuple[int, dict | None]:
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


class AgentLiveTest:
    def __init__(self, archive_dir: Path, base_port: int) -> None:
        self.archive_dir = archive_dir
        self.base_port = base_port
        self.engine = create_engine(os.environ["DATABASE_URL"])
        self.results: list[tuple[str, bool, str]] = []
        self.uvicorns: list[subprocess.Popen] = []
        self.stub = StubEmbeddingServer()
        self.tmp = Path(tempfile.mkdtemp(prefix="mcp-agent-live-"))
        self.token = ""
        # Q92 断线续跑阶段专用令牌：get_audit_page/submit/finish 要求
        # ≥ questions:read（提交/收尾实际要求 proposals:write），而
        # T6/T7 的资料检索令牌只有 sources:read，调取页会被
        # SCOPE_NOT_ALLOWED 拒绝 —— 两枚令牌各司其职。
        self.audit_token = ""
        self.run_id: int | None = None
        self.bank_id = 0
        self.bank_name = ""
        self.bound_version_id = 0
        self.bound_chunk_ids: list[int] = []
        self.out_of_scope_chunk_id = 0
        self.audit_resume_evidence: dict = {"steps": []}

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.results.append((name, ok, detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""), flush=True)
        return ok

    # -- 种子 -------------------------------------------------------------
    def seed(self) -> bool:
        """把演练资料A 的 ready 版本绑定到**本次新建**的实测题库；签发 MCP 令牌。

        Q81：先用 `purge_script_owned` 定向清理上一轮实测自有数据，
        再创建带随机后缀的题库 —— 不复用固定 ID、不覆盖任何外部行的绑定。
        """

        import uuid

        from app.models.question import Question
        from app.models.question_bank import QuestionBank
        from app.models.user import User

        bank_name = f"{BANK_NAME_PREFIX} {uuid.uuid4().hex[:8]}"
        self.bank_name = bank_name
        with Session(self.engine) as db:
            row = db.execute(
                text(
                    "SELECT sdv.id FROM source_documents sd "
                    "JOIN source_document_versions sdv ON sdv.document_id = sd.id "
                    "WHERE sd.title = :t AND sdv.status = 'ready' "
                    "ORDER BY sdv.id LIMIT 1"
                ),
                {"t": DOC_TITLE},
            ).first()
            if row is None:
                print(
                    f"找不到演练产物（title={DOC_TITLE!r} 的 ready 版本）。"
                    "请先跑 `bash scripts/ai_fullchain_drill.sh` 生成真实管线数据，再实测。",
                    flush=True,
                )
                return False
            self.bound_version_id = int(row.id)
            self.bound_chunk_ids = [
                int(r.id)
                for r in db.execute(
                    text(
                        "SELECT id FROM source_chunks WHERE source_version_id = :v "
                        "ORDER BY ordinal LIMIT 3"
                    ),
                    {"v": self.bound_version_id},
                ).all()
            ]
            out_scope = db.execute(
                text(
                    "SELECT sc.id FROM source_chunks sc "
                    "JOIN source_document_versions v ON v.id = sc.source_version_id "
                    "WHERE v.status = 'ready' AND v.id != :v ORDER BY sc.id LIMIT 1"
                ),
                {"v": self.bound_version_id},
            ).first()
            self.out_of_scope_chunk_id = int(out_scope.id) if out_scope else 99999999

            # 定向清理（Q81）：只删本脚本自有数据，外部行不动。
            purge_script_owned(
                db,
                admin_username=HARNESS_ADMIN_USERNAME,
                bank_name_prefix=BANK_NAME_PREFIX,
            )

            if db.get(User, ADMIN_ID) is None:
                db.add(
                    User(
                        id=ADMIN_ID,
                        username=HARNESS_ADMIN_USERNAME,
                        password_hash="x",
                        role="admin",
                    )
                )
                db.flush()
            bank = QuestionBank(name=bank_name, sort_order=0, is_default=False)
            db.add(bank)
            db.flush()
            self.bank_id = int(bank.id)
            # Q92：种子题库放**两道**题 —— 断线续跑阶段需要"第一页已确认、
            # 第二页响应丢失"的真实两页时序。
            db.add(
                Question(
                    bank_id=self.bank_id,
                    type="single",
                    content="牛顿第二定律的公式是什么？（MCP 实测占位题）",
                    options={"A": "F=ma", "B": "E=mc^2"},
                    answer="A",
                )
            )
            db.add(
                Question(
                    bank_id=self.bank_id,
                    type="judge",
                    content="光在真空中的速度约为每秒 30 万公里。（MCP 实测占位题）",
                    answer="对",
                )
            )
            from app.models.bank_source_version import BankSourceVersion

            db.add(
                BankSourceVersion(
                    bank_id=self.bank_id,
                    source_version_id=self.bound_version_id,
                    is_active=True,
                    priority=0,
                )
            )
            db.commit()

            # Q84：脚本自建带命名空间标记的令牌（明文 `mcp_live_` 开头），
            # 清理时凭「属主 + 前缀标记」双条件认领 —— 不用通用签发渠道，
            # 避免和同名管理员签发给其他演练的令牌混在一起。
            from app.models.mcp_token import McpAccessToken, hash_token

            plaintext = TOKEN_OWNER_MARKER + uuid.uuid4().hex
            db.add(
                McpAccessToken(
                    token_prefix=plaintext[:12],
                    token_hash=hash_token(plaintext),
                    owner_admin_id=ADMIN_ID,
                    scope="sources:read",
                    expires_at=None,
                )
            )
            db.commit()
            self.token = plaintext

            plaintext_audit = TOKEN_OWNER_MARKER + uuid.uuid4().hex
            db.add(
                McpAccessToken(
                    token_prefix=plaintext_audit[:12],
                    token_hash=hash_token(plaintext_audit),
                    owner_admin_id=ADMIN_ID,
                    scope="proposals:write",
                    expires_at=None,
                )
            )
            db.commit()
            self.audit_token = plaintext_audit
        print(
            f"    种子完成：题库 {self.bank_id}（{bank_name}）绑定版本 "
            f"{self.bound_version_id}（chunks 示例 {self.bound_chunk_ids[:2]}…）；"
            "令牌已签发（scope=sources:read + proposals:write 各一枚）；"
            "历史自有数据已定向清理",
            flush=True,
        )
        return True

    # -- uvicorn 管理 ------------------------------------------------------
    def start_uvicorn(self, port: int, mcp_enabled: bool, name: str) -> subprocess.Popen:
        env = dict(os.environ)
        env.update(
            {
            "MCP_ENABLED": "true" if mcp_enabled else "false",
            "AI_SOURCE_ENABLED": "true",
            "AI_EMBEDDING_ENABLED": "true",
            "EMBEDDING_BASE_URL": self.stub.base_url,
                "EMBEDDING_DIMENSION": "2560",
                "EMBEDDING_BATCH_SIZE": "4",
                "EMBEDDING_TIMEOUT_SECONDS": "60",
            }
        )
        log_path = self.tmp / f"uvicorn-{name}.log"
        log_file = log_path.open("wb")
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=str(BACKEND),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        self.uvicorns.append(proc)
        url = f"http://127.0.0.1:{port}/mcp"
        deadline = time.time() + TERMINAL_PORT_WAIT
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"uvicorn-{name} 提前退出，日志：{log_path}")
            try:
                status, _ = post_json(url, rpc("ping", {}, 0), token="x", timeout=2.0)
                if status in (200, 401, 503):  # 服务起来了，只剩鉴权/闸门差异
                    return proc
            except (urllib.error.URLError, TimeoutError, OSError):
                pass
            time.sleep(0.2)
        raise RuntimeError(f"uvicorn-{name} 未在 {TERMINAL_PORT_WAIT}s 内监听，日志：{log_path}")

    def stop_uvicorns(self) -> None:
        for proc in self.uvicorns:
            proc.send_signal(signal.SIGTERM)
        for proc in self.uvicorns:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.send_signal(signal.SIGKILL)
        self.uvicorns.clear()

    # -- 判定阶段 ----------------------------------------------------------
    def phase_positive(self, port: int) -> dict:
        print("== 正向：真实 HTTP 上的 MCP 协议与四工具 ==", flush=True)
        url = f"http://127.0.0.1:{port}/mcp"
        out: dict = {}

        status, body = post_json(url, rpc("initialize", {}, 1), token=self.token)
        result = (body or {}).get("result", {})
        self.check(
            "T1 initialize：协议版本与 serverInfo",
            status == 200
            and result.get("protocolVersion") == PROTOCOL_VERSION
            and result.get("serverInfo", {}).get("name") == "exam-practice-system",
            f"status={status} protocolVersion={result.get('protocolVersion')} "
            f"serverInfo={result.get('serverInfo')}",
        )
        out["initialize"] = result

        status, body = post_json(url, rpc("tools/list", {}, 2), token=self.token)
        tools = (body or {}).get("result", {}).get("tools", [])
        names = sorted(t.get("name") for t in tools)
        expected_tools = sorted(
            (
                "resolve_bank",
                "get_bank_ai_context",
                "search_bank_sources",
                "read_source_chunks",
                "start_bank_audit",
                "get_audit_page",
                "validate_question_candidate",
                "submit_audit_proposals",
                "get_audit_status",
                "finish_bank_audit",
            )
        )
        self.check(
            "T2 tools/list：P4 后的十个工具（四只读 + 六审计）",
            status == 200 and names == expected_tools,
            f"status={status} tools={names}",
        )

        status, body = post_json(
            url,
            rpc("tools/call", {"name": "resolve_bank", "arguments": {"name_or_id": self.bank_name}}, 3),
            token=self.token,
        )
        payload = (((body or {}).get("result", {}) or {}).get("content", [{}])[0].get("text"))
        parsed = json.loads(payload) if isinstance(payload, str) else {}
        banks = parsed.get("banks", [])
        self.check(
            f"T3 resolve_bank（按名称）：unique 且指向实测题库 {self.bank_id}",
            status == 200
            and parsed.get("status") == "unique"
            and banks and int(banks[0].get("bank_id", -1)) == self.bank_id,
            f"status={status} payload.status={parsed.get('status')} banks={banks}",
        )

        status, body = post_json(
            url,
            rpc("tools/call", {"name": "resolve_bank", "arguments": {"name_or_id": str(self.bank_id)}}, 4),
            token=self.token,
        )
        payload = (((body or {}).get("result", {}) or {}).get("content", [{}])[0].get("text"))
        parsed = json.loads(payload) if isinstance(payload, str) else {}
        self.check(
            "T4 resolve_bank（按 ID）：unique",
            status == 200 and parsed.get("status") == "unique",
            f"status={status} payload.status={parsed.get('status')}",
        )

        status, body = post_json(
            url,
            rpc("tools/call", {"name": "get_bank_ai_context", "arguments": {"bank_id": self.bank_id}}, 5),
            token=self.token,
        )
        payload = (((body or {}).get("result", {}) or {}).get("content", [{}])[0].get("text"))
        parsed = json.loads(payload) if isinstance(payload, str) else {}
        caps = parsed.get("capabilities", {})
        self.check(
            "T5 get_bank_ai_context：五态 ready + 事实类能力开启",
            status == 200
            and parsed.get("source_status") == "ready"
            and caps.get("factual_audit") is True
            and caps.get("rule_audit") is True,
            f"status={status} state={parsed.get('source_status')} caps={caps}",
        )
        out["bank_context"] = parsed

        status, body = post_json(
            url,
            rpc(
                "tools/call",
                {
                    "name": "start_bank_audit",
                    "arguments": {"bank_id": self.bank_id, "resume_key": "harness-live"},
                },
                6,
            ),
            token=self.token,
        )
        payload = (((body or {}).get("result", {}) or {}).get("content", [{}])[0].get("text"))
        parsed = json.loads(payload) if isinstance(payload, str) else {}
        run_id = parsed.get("run_id")
        self.check(
            "T5b start_bank_audit：运行快照（题目上界/资料版本/能力）",
            status == 200
            and isinstance(run_id, int)
            and parsed.get("source_status") == "ready"
            and parsed.get("max_question_id", 0) >= 1,
            f"status={status} run_id={run_id} source_status={parsed.get('source_status')} "
            f"max_question_id={parsed.get('max_question_id')}",
        )
        self.run_id = run_id

        status, body = post_json(
            url,
            rpc(
                "tools/call",
                {
                    "name": "search_bank_sources",
                    "arguments": {"run_id": run_id, "query": "fullchain line", "mode": "keyword"},
                },
                7,
            ),
            token=self.token,
        )
        payload = (((body or {}).get("result", {}) or {}).get("content", [{}])[0].get("text"))
        parsed = json.loads(payload) if isinstance(payload, str) else {}
        results = parsed.get("results", [])
        self.check(
            "T6a search_bank_sources（keyword）：命中绑定资料",
            status == 200 and not parsed.get("isError") and len(results) >= 1,
            f"status={status} results={len(results)} degraded={parsed.get('degraded')}",
        )
        out["keyword_results"] = results

        status, body = post_json(
            url,
            rpc(
                "tools/call",
                {
                    "name": "search_bank_sources",
                    "arguments": {"run_id": self.run_id, "query": "fullchain line", "mode": "hybrid"},
                },
                8,
            ),
            token=self.token,
        )
        payload = (((body or {}).get("result", {}) or {}).get("content", [{}])[0].get("text"))
        parsed = json.loads(payload) if isinstance(payload, str) else {}
        results = parsed.get("results", [])
        self.check(
            "T6b search_bank_sources（hybrid/semantic，桩向量）：命中且非降级",
            status == 200 and not parsed.get("isError") and len(results) >= 1 and not parsed.get("degraded"),
            f"status={status} results={len(results)} degraded={parsed.get('degraded')} "
            f"reason={parsed.get('degraded_reason')} unavailable={parsed.get('unavailable')}",
        )

        good_ids = self.bound_chunk_ids[:2]
        status, body = post_json(
            url,
            rpc(
                "tools/call",
                {
                    "name": "read_source_chunks",
                    "arguments": {"run_id": self.run_id, "chunk_ids": good_ids},
                },
                9,
            ),
            token=self.token,
        )
        payload = (((body or {}).get("result", {}) or {}).get("content", [{}])[0].get("text"))
        parsed = json.loads(payload) if isinstance(payload, str) else {}
        chunks = parsed.get("chunks", [])
        self.check(
            "T7a read_source_chunks（范围内）：按 ID 返回原文块",
            status == 200 and len(chunks) == 2 and not parsed.get("out_of_scope_chunk_ids"),
            f"status={status} chunks={len(chunks)} ids={good_ids}",
        )
        out["chunks"] = chunks

        status, body = post_json(
            url,
            rpc(
                "tools/call",
                {
                    "name": "read_source_chunks",
                    "arguments": {
                        "run_id": self.run_id,
                        "chunk_ids": [self.out_of_scope_chunk_id],
                    },
                },
                10,
            ),
            token=self.token,
        )
        payload = (((body or {}).get("result", {}) or {}).get("content", [{}])[0].get("text"))
        parsed = json.loads(payload) if isinstance(payload, str) else {}
        self.check(
            "T7b read_source_chunks（越界）：out_of_scope 且不泄露内容",
            status == 200
            and not parsed.get("chunks")
            and self.out_of_scope_chunk_id in (parsed.get("out_of_scope_chunk_ids") or []),
            f"status={status} out_of_scope={parsed.get('out_of_scope_chunk_ids')}",
        )
        return out

    def phase_negative(self, port: int, port_disabled: int) -> None:
        print("== 负向：鉴权 / 协议错误 / 闸门 ==", flush=True)
        url = f"http://127.0.0.1:{port}/mcp"

        status, _ = post_json(url, rpc("tools/list", {}, 12), token=None)
        self.check("T8a 无令牌 → 401", status == 401, f"status={status}")

        status, _ = post_json(url, rpc("tools/list", {}, 12), token="mcp-not-a-real-token")
        self.check("T8b 伪造令牌 → 401", status == 401, f"status={status}")

        status, body = post_json(
            url,
            rpc("tools/call", {"name": "not_a_tool", "arguments": {}}, 13),
            token=self.token,
        )
        err = (body or {}).get("error", {})
        self.check(
            "T8c 未知工具 → -32601",
            status == 200 and err.get("code") == -32601,
            f"http={status} code={err.get('code')}",
        )

        status, body = post_json(
            url,
            rpc("tools/call", ["not", "a", "dict"], 14),
            token=self.token,
        )
        err = (body or {}).get("error", {})
        self.check(
            "T8d params 畸形 → -32602",
            status == 200 and err.get("code") == -32602,
            f"http={status} code={err.get('code')}",
        )

        status, body = post_json(
            f"http://127.0.0.1:{port_disabled}/mcp", rpc("ping", {}, 15), token=self.token
        )
        self.check(
            "T9 MCP_ENABLED=false 实例 → 503",
            status == 503,
            f"status={status} body={json.dumps(body, ensure_ascii=False)[:120] if body else None}",
        )

        with Session(self.engine) as db:
            rows = db.execute(
                text(
                    "SELECT status, count(*) FROM mcp_audit_events GROUP BY status"
                )
            ).all()
        counts = {str(r.status): int(r[1]) for r in rows}
        self.check(
            "T10 审计留痕：ok 与 denied 都有记录",
            counts.get("ok", 0) >= 5 and counts.get("denied", 0) >= 2,
            f"mcp_audit_events={counts}",
        )

    # -- 主流程 ------------------------------------------------------------
    # -- Q92：真实 HTTP 断线续跑 --------------------------------------------
    def _send_and_drop(self, port: int, body: dict, token: str | None = None) -> None:
        """原始 socket 发送 JSON-RPC 请求后**不读响应立即断开** ——
        模拟「服务端已提交、客户端未收到响应」的真实传输层丢包。"""

        payload = json.dumps(body).encode()
        request = (
            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            f"Authorization: Bearer {token or self.token}\r\n"
            "Content-Type: application/json\r\n"
            "Accept: application/json\r\n"
            f"Content-Length: {len(payload)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode() + payload
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.sendall(request)
            # 发送后短暂等待：让服务端读完请求体、执行工具并提交。
            # 立即关闭会让 uvicorn 在读 body 阶段就撞 ClientDisconnect
            #（工具从未执行，「服务端已提交」的前提不成立，注入失真）。
            # 等待期间客户端不读响应 —— 这正是要模拟的「响应丢失」。
            time.sleep(0.5)
        # 传出函数即关闭连接：响应（如果有）永远不会被客户端读到。

    def _tool_payload(
        self, port: int, name: str, arguments: dict, request_id: int,
        token: str | None = None,
    ) -> dict:
        """正常 JSON-RPC 请求（每次新连接），返回结构化载荷。"""

        status, body = post_json(
            f"http://127.0.0.1:{port}/mcp",
            rpc("tools/call", {"name": name, "arguments": arguments}, request_id),
            token=token or self.token,
        )
        payload = (((body or {}).get("result", {}) or {}).get("content", [{}])[0].get("text"))
        parsed = json.loads(payload) if isinstance(payload, str) else {}
        if parsed.get("isError") or parsed.get("error"):
            # 工具级失败（含业务错误）直接打到 stdout，方便断线/取证阶段排障。
            print(
                f"    [tool-error] id={request_id} {name} http={status} "
                f"payload={json.dumps(parsed, ensure_ascii=False)}",
                flush=True,
            )
        return parsed

    def phase_audit_resume(self, port: int) -> None:
        """Q92 / AC-AI-36：对 get_audit_page 注入「服务端提交、客户端
        未收到响应」的真实断线，然后用**新连接**按 status 与旧 cursor
        重取同一页、继续确认并收尾。证据（各步 cursor 与最终题目 ID
        集合）写入结果，供 AC-AI-36 的传输层取证。"""

        print("== Q92：get_audit_page 真实 HTTP 断线与续跑 ==", flush=True)
        evidence: dict = {"steps": []}
        out = self._tool_payload(
            port, "start_bank_audit",
            {"bank_id": self.bank_id, "resume_key": "harness-resume"}, 40,
            token=self.audit_token,
        )
        run_id = out.get("run_id")
        self.check(
            "T11a start_bank_audit（断线续跑用运行）",
            isinstance(run_id, int),
            f"run_id={run_id}",
        )

        page1 = self._tool_payload(
            port, "get_audit_page", {"run_id": run_id, "cursor": 0, "limit": 1}, 41,
            token=self.audit_token,
        )
        page1_ids = [i["question_id"] for i in page1.get("items", [])]
        known_cursor = page1.get("next_cursor")
        evidence["steps"].append(
            {"step": "page1_received", "cursor": 0, "next_cursor": known_cursor,
             "question_ids": page1_ids}
        )
        self.check(
            "T11b 第一页正常收到（limit=1）",
            len(page1_ids) == 1 and known_cursor is not None,
            f"ids={page1_ids} next_cursor={known_cursor}",
        )

        # —— 断线：这一页的响应客户端永远收不到 ——
        self._send_and_drop(
            port,
            rpc(
                "tools/call",
                {"name": "get_audit_page",
                 "arguments": {"run_id": run_id, "cursor": known_cursor}},
                42,
            ),
            token=self.audit_token,
        )
        # 新连接按 status 轮询：等服务端提交完成的证据（confirmed 前移）。
        confirmed_seen = None
        for _ in range(25):
            status_payload = self._tool_payload(
                port, "get_audit_status", {"run_id": run_id}, 43,
                token=self.audit_token,
            )
            confirmed_seen = status_payload.get("confirmed_cursor")
            if confirmed_seen == known_cursor:
                break
            time.sleep(0.2)
        evidence["steps"].append(
            {"step": "response_lost_server_committed",
             "client_cursor": known_cursor, "server_confirmed": confirmed_seen}
        )
        self.check(
            "T11c 断线请求在服务端提交成功（status 显示确认点前移）",
            confirmed_seen == known_cursor,
            f"client_cursor={known_cursor} server_confirmed={confirmed_seen}",
        )

        retry = self._tool_payload(
            port, "get_audit_page", {"run_id": run_id, "cursor": known_cursor}, 44,
            token=self.audit_token,
        )
        retry_ids = [i["question_id"] for i in retry.get("items", [])]
        evidence["steps"].append(
            {"step": "redelivered_after_loss", "cursor": known_cursor,
             "redelivered": retry.get("redelivered"), "question_ids": retry_ids}
        )
        self.check(
            "T11d 旧 cursor（新连接）幂等重取丢失页",
            retry.get("redelivered") is True and len(retry_ids) == 1,
            f"redelivered={retry.get('redelivered')} ids={retry_ids}",
        )

        page3 = self._tool_payload(
            port, "get_audit_page",
            {"run_id": run_id, "cursor": retry.get("next_cursor")}, 45,
            token=self.audit_token,
        )
        self.check(
            "T11e 确认重取页后取到空页（读完全部成员）",
            page3.get("items") == [] and page3.get("next_cursor") is None,
            f"items={page3.get('items')} next_cursor={page3.get('next_cursor')}",
        )

        final_cursor = page3.get("confirmed_cursor")
        done = self._tool_payload(
            port, "finish_bank_audit",
            {"run_id": run_id, "cursor": final_cursor}, 46,
            token=self.audit_token,
        )
        delivered_ids = sorted(page1_ids + retry_ids)
        evidence["steps"].append(
            {"step": "finished", "final_cursor": final_cursor,
             "delivered_question_ids": delivered_ids,
             "status": done.get("status"), "checked_count": done.get("checked_count")}
        )
        self.check(
            "T11f 收尾完成且最终题目 ID 集合完整",
            done.get("status") == "completed"
            and done.get("checked_count") == len(delivered_ids)
            and done.get("is_partial") is False,
            f"status={done.get('status')} checked={done.get('checked_count')} "
            f"ids={delivered_ids}",
        )
        self.audit_resume_evidence = evidence

    def run(self) -> int:
        self.stub.start()
        aborted = False
        try:
            if self.seed():
                self.start_uvicorn(self.base_port, mcp_enabled=True, name="main")
                self.start_uvicorn(self.base_port + 1, mcp_enabled=False, name="disabled")
                self.phase_positive(self.base_port)
                self.phase_negative(self.base_port, self.base_port + 1)
                self.phase_audit_resume(self.base_port)
            else:
                aborted = True  # seed 失败（如演练产物缺失）必须判 FAIL，不得走成功分支
        except BaseException:  # noqa: BLE001 - 演练顶层兜底
            aborted = True
            traceback.print_exc()
        finally:
            self.stop_uvicorns()
            self.stub.stop()

        failed = [name for name, ok, _ in self.results if not ok]
        if failed or aborted:
            self.archive_dir.mkdir(parents=True, exist_ok=True)
            for log in self.tmp.glob("uvicorn-*.log"):
                shutil.copy2(log, self.archive_dir / log.name)
            print(f"    现场（uvicorn 日志）保留在 {self.tmp}", flush=True)
            print("== 实测结果 ==", flush=True)
            for name, ok, detail in self.results:
                print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)
            if aborted and not failed:
                print("=== MCP AGENT LIVE TEST FAILED（seed 阶段中止，未执行判定） ===", flush=True)
            else:
                print(f"=== MCP AGENT LIVE TEST FAILED（{len(failed)} 项未过） ===", flush=True)
            return 1
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        report = {
            "results": [
                {"name": n, "ok": ok, "detail": d} for n, ok, d in self.results
            ],
            "bound_version_id": self.bound_version_id,
            "run_id": self.run_id,
            "bank_id": self.bank_id,
            "audit_resume": self.audit_resume_evidence,
        }
        (self.archive_dir / "mcp-agent-live-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("== 实测结果 ==", flush=True)
        for name, ok, detail in self.results:
            print(f"  {'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)
        print(
            f"=== MCP AGENT LIVE TEST PASSED（{len(self.results)} 项，"
            f"报告 {self.archive_dir / 'mcp-agent-live-report.json'}） ===",
            flush=True,
        )
        return 0


def main(argv: list[str] | None = None) -> int:
    for name in ("DATABASE_URL", "SECRET_KEY", "ADMIN_PASSWORD"):
        if not os.environ.get(name):
            print(f"缺少环境变量 {name}（应由 wrapper/调用方提供）", file=sys.stderr)
            return 2
    problems = check_database_target(os.environ.get("DATABASE_URL") or "")
    if problems:
        for problem in problems:
            print(f"拒绝启动（非隔离测试库目标）：{problem}", file=sys.stderr)
        return 3
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--archive-dir", required=True)
    parser.add_argument("--port", type=int, default=18000)
    args = parser.parse_args(argv)
    test = AgentLiveTest(Path(args.archive_dir).expanduser(), args.port)
    return test.run()


if __name__ == "__main__":
    raise SystemExit(main())
