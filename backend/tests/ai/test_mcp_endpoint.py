"""P3：`/mcp` 端点的协议分发、鉴权顺序与审计（§10.1；AC-AI-15、17、19）。

`/mcp` 的 HTTP 壳很薄：分类（`_classify_body`）与分发（`_handle_request`）
都是可以直接调用的函数，所以**协议语义全部在无 HTTP 的层面钉住**；
路由结构与闸门挂接用 app.routes 的结构断言（P1 的先例）。
`MCP_ENABLED=false` 的 503 行为由 `ai_switch_off_smoke.sh` 在真应用上覆盖。
"""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone

from app.api import mcp as mcp_module
from app.models.mcp_token import McpAuditEvent, McpAccessToken
from app.services import ai_mcp_tokens
from fastapi import HTTPException

from .fixtures import sqlite_session

NOW = datetime.now(timezone.utc)


def rpc(method: str, **params: object) -> dict:
    body: dict = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params:
        body["params"] = params
    return body


def payload_of(response) -> dict:
    return json.loads(response.body)


class ClassifyTests(unittest.TestCase):
    def test_parse_error(self) -> None:
        kind, _ = mcp_module._classify_body(b"{not json")
        self.assertEqual(kind, mcp_module._PARSE_ERROR)

    def test_notification_by_prefix_or_missing_id(self) -> None:
        for body in (
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
            b'{"jsonrpc":"2.0","method":"ping"}',
        ):
            with self.subTest(body=body):
                kind, _ = mcp_module._classify_body(body)
                self.assertEqual(kind, mcp_module._NOTIFICATION)

    def test_invalid_request(self) -> None:
        for raw in (
            b"[1,2,3]",
            b'{"id":1,"method":"ping"}',
            b'{"jsonrpc":"2.0","id":1}',
        ):
            with self.subTest(raw=raw):
                kind, _ = mcp_module._classify_body(raw)
                self.assertEqual(kind, mcp_module._INVALID)

    def test_plain_request(self) -> None:
        raw = json.dumps(rpc("ping")).encode()
        kind, body = mcp_module._classify_body(raw)
        self.assertEqual(kind, mcp_module._REQUEST)
        assert body is not None
        self.assertEqual(body["method"], "ping")


class HandleRequestTests(unittest.TestCase):
    def _make_token(self, db, *, scope: str = "sources:read", **kw: object) -> str:
        plaintext, _ = ai_mcp_tokens.create_token(
            db, owner_admin_id=1, scope=scope, **kw
        )
        return plaintext

    # ---- AC-AI-15：无令牌 / 未知 / 撤销 / 过期一律拒绝，且留审计 ----

    def _denied(self, db, bearer: str | None, body: dict) -> tuple[int, dict]:
        response = mcp_module._handle_request(db, bearer, body)
        return response.status_code, payload_of(response)

    def test_missing_token_is_401_and_audited(self) -> None:
        with sqlite_session() as db:
            code, payload = self._denied(db, None, rpc("tools/list"))
            self.assertEqual(code, 401)
            self.assertEqual(payload["error"]["data"]["reason"], "MALFORMED")
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.status, "denied")
            self.assertEqual(
                event.token_prefix, ai_mcp_tokens.ANONYMOUS_TOKEN_PREFIX
            )

    def test_rejected_caller_identity_is_anonymous_never_echoed(self) -> None:
        """Q56/AUD-AI-06：鉴权失败**不**把请求里的 Bearer 片段写进审计。

        两种坏情况都要挡住：未知令牌（调用者自编的字符串，写进去等于让他往
        审计表里写内容）与撤销令牌（那是真实令牌的前缀）。
        """

        with sqlite_session() as db:
            fake = "mcp_" + "F" * 43
            self._denied(db, fake, rpc("tools/list"))
            revoked_plaintext = self._make_token(db)
            row = ai_mcp_tokens.authenticate(db, revoked_plaintext)
            ai_mcp_tokens.revoke_token(db, row.id)
            self._denied(db, revoked_plaintext, rpc("tools/list"))

            events = db.query(McpAuditEvent).order_by(McpAuditEvent.id).all()
            self.assertEqual(len(events), 2)
            for event in events:
                self.assertEqual(
                    event.token_prefix, ai_mcp_tokens.ANONYMOUS_TOKEN_PREFIX
                )
            dumped = json.dumps(
                [
                    {"prefix": e.token_prefix, "tool": e.tool, "resource": e.resource_id}
                    for e in events
                ]
            )
            self.assertNotIn("FFFF", dumped, "不能留调用者自编的片段")
            self.assertNotIn(revoked_plaintext[:12], dumped, "不能留真实令牌前缀")
            self.assertNotIn(fake[:12], dumped)

    def test_unknown_token_is_401(self) -> None:
        with sqlite_session() as db:
            code, payload = self._denied(db, "mcp_" + "z" * 43, rpc("tools/list"))
            self.assertEqual(code, 401)
            self.assertEqual(payload["error"]["data"]["reason"], "UNKNOWN")

    def test_revoked_and_expired_tokens_are_401(self) -> None:
        with sqlite_session() as db:
            plaintext = self._make_token(db)
            row = ai_mcp_tokens.authenticate(db, plaintext)
            ai_mcp_tokens.revoke_token(db, row.id)
            code, payload = self._denied(db, plaintext, rpc("tools/list"))
            self.assertEqual(
                (code, payload["error"]["data"]["reason"]),
                (401, "REVOKED"),
            )

            expired = self._make_token(
                db, expires_at=NOW - timedelta(seconds=1)
            )
            code, payload = self._denied(db, expired, rpc("tools/list"))
            self.assertEqual(
                (code, payload["error"]["data"]["reason"]),
                (401, "EXPIRED"),
            )

    def test_auth_error_message_never_echoes_token(self) -> None:
        """错误响应里连前缀都不出现 —— 不教别人"这把钥匙长什么样"。"""

        with sqlite_session() as db:
            leaked = "mcp_SECRETVALUE123456"
            _, payload = self._denied(db, leaked, rpc("tools/list"))
            self.assertNotIn("SECRETVALUE", json.dumps(payload))

    # ---- 协议 ----

    def test_initialize_returns_protocol_version_and_server_info(self) -> None:
        with sqlite_session() as db:
            token = self._make_token(db)
            response = mcp_module._handle_request(
                db, token, rpc("initialize", protocolVersion="2025-06-18",
                               capabilities={}, clientInfo={"name": "t"})
            )
            result = payload_of(response)["result"]
            self.assertEqual(result["protocolVersion"], mcp_module.PROTOCOL_VERSION)
            self.assertIn("tools", result["capabilities"])
            self.assertEqual(result["serverInfo"]["name"], "exam-practice-system")

    def test_ping(self) -> None:
        with sqlite_session() as db:
            token = self._make_token(db)
            response = mcp_module._handle_request(db, token, rpc("ping"))
            self.assertEqual(payload_of(response)["result"], {})

    def test_tools_list_is_exactly_the_whitelist(self) -> None:
        """AC-AI-17：列表就是全部能力面，且没有写入/审批/SQL 工具。"""

        with sqlite_session() as db:
            token = self._make_token(db)
            response = mcp_module._handle_request(db, token, rpc("tools/list"))
            tools = payload_of(response)["result"]["tools"]
            self.assertEqual(
                sorted(t["name"] for t in tools),
                [
                    "finish_bank_audit",
                    "get_audit_page",
                    "get_audit_status",
                    "get_bank_ai_context",
                    "read_source_chunks",
                    "resolve_bank",
                    "search_bank_sources",
                    "start_bank_audit",
                    "submit_audit_proposals",
                    "validate_question_candidate",
                    "withdraw_audit_proposal",
                ],
            )
            # AC-AI-17 的 P4 收窄口径：暂存候选（submit_audit_proposals）合法；
            # 正式题目写入/删除/审批工具永远没有。
            banned = ("create", "update", "delete", "approve", "reject",
                      "sql", "exec", "vector", "accept", "publish")
            for tool in tools:
                with self.subTest(tool=tool["name"]):
                    self.assertFalse(
                        any(word in tool["name"].lower() for word in banned)
                    )
                    self.assertIn("inputSchema", tool)

    def test_unknown_tool_is_method_not_found_and_audited(self) -> None:
        with sqlite_session() as db:
            token = self._make_token(db)
            response = mcp_module._handle_request(
                db, token,
                rpc("tools/call", name="delete_question", arguments={}),
            )
            payload = payload_of(response)
            self.assertEqual(payload["error"]["code"], -32601)
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.status, "denied")
            self.assertEqual(event.tool, "delete_question")

    def test_arguments_of_the_wrong_shape_are_audited_too(self) -> None:
        """Q56/AUD-AI-06：入参形状错误也要留痕，否则它是审计盲区。"""

        with sqlite_session() as db:
            token = self._make_token(db)
            response = mcp_module._handle_request(
                db, token,
                rpc("tools/call", name="resolve_bank", arguments="不是对象"),
            )
            self.assertEqual(payload_of(response)["error"]["code"], -32602)
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.status, "denied")
            self.assertEqual(event.tool, "resolve_bank")
            self.assertEqual(event.token_prefix[:4], "mcp_", "已认证调用者记录库内 prefix")

    def test_unknown_method_is_audited(self) -> None:
        """已认证调用者请求未实现的方法：同样是一条被拒的调用。"""

        with sqlite_session() as db:
            token = self._make_token(db)
            response = mcp_module._handle_request(db, token, rpc("resources/read"))
            self.assertEqual(payload_of(response)["error"]["code"], -32601)
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.status, "denied")
            self.assertEqual(event.tool, "resources/read")

    def test_wrong_scope_token_gets_structured_scope_error(self) -> None:
        """层级 scope：sources:read 读不了题目内容（get_audit_page 需要 ≥2），
        也提不了候选（validate/submit 需要 proposals:write）。"""

        with sqlite_session() as db:
            token = self._make_token(db, scope="sources:read")
            response = mcp_module._handle_request(
                db, token,
                rpc("tools/call", name="get_audit_page",
                    arguments={"run_id": 1, "cursor": 0}),
            )
            result = payload_of(response)["result"]
            self.assertTrue(result["isError"])
            self.assertEqual(
                result["structuredContent"]["error"]["code"], "SCOPE_NOT_ALLOWED"
            )
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.status, "error")

    def test_read_only_token_cannot_submit_proposals(self) -> None:
        """AC-AI-20 的机制基础：sources:read 钥匙永远提不了候选。"""

        with sqlite_session() as db:
            token = self._make_token(db, scope="sources:read")
            response = mcp_module._handle_request(
                db, token,
                rpc("tools/call", name="submit_audit_proposals",
                    arguments={"run_id": 1, "idempotency_key": "k", "items": []}),
            )
            result = payload_of(response)["result"]
            self.assertTrue(result["isError"])
            self.assertEqual(
                result["structuredContent"]["error"]["code"], "SCOPE_NOT_ALLOWED"
            )

    # ---- tools/call 全链路 + 审计 ----

    def test_tool_call_roundtrip_and_audit_fields(self) -> None:
        with sqlite_session() as db:
            token = self._make_token(db)
            response = mcp_module._handle_request(
                db, token,
                rpc("tools/call", name="resolve_bank",
                    arguments={"name_or_id": "不存在"}),
            )
            result = payload_of(response)["result"]
            self.assertFalse(result["isError"])
            self.assertEqual(
                result["structuredContent"]["status"], "not_found"
            )
            # content 里是同一份 JSON（给纯文本客户端）。
            self.assertEqual(
                json.loads(result["content"][0]["text"]),
                result["structuredContent"],
            )
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.status, "ok")
            self.assertEqual(event.tool, "resolve_bank")
            self.assertEqual(event.result_count, 0)
            self.assertGreaterEqual(event.duration_ms, 0)

    def test_audit_does_not_carry_query_or_content(self) -> None:
        """AC-AI-19：query 全文与 chunk 正文不能进审计。"""

        with sqlite_session() as db:
            from app.models.question_bank import QuestionBank

            db.add(QuestionBank(id=1, name="审计库", sort_order=0, is_default=False))
            db.commit()
            token = self._make_token(db)
            run_id = mcp_module.ai_mcp_tools.start_bank_audit(
                db, token_id=1, bank_id=1
            )["run_id"]
            secret_query = "INJECTION-QUERY-XYZ"
            mcp_module._handle_request(
                db, token,
                rpc("tools/call", name="search_bank_sources",
                    arguments={"run_id": run_id, "query": secret_query,
                               "mode": "keyword"}),
            )
            dumped = json.dumps(
                [row.__dict__ for row in db.query(McpAuditEvent).all()],
                default=str,
            )
            self.assertNotIn(secret_query, dumped)
            # 传给审计的资源标识只有 run_id，不是查询文本。
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.resource_id, str(run_id))

    def test_last_used_is_touched_after_call(self) -> None:
        with sqlite_session() as db:
            token = self._make_token(db)
            plaintext = token
            row = db.query(McpAccessToken).one()
            self.assertIsNone(row.last_used_at)
            mcp_module._handle_request(
                db, plaintext, rpc("tools/call", name="resolve_bank",
                                   arguments={"name_or_id": "x"})
            )
            db.refresh(row)
            self.assertIsNotNone(row.last_used_at)


class PayloadEntryTests(unittest.TestCase):
    """Q62/RA-AI-04 + Q63/RA-AI-05：原始字节层的入口 —— **先鉴权，再分类**。

    旧行为：JSON 解析错误、无 id 通知、非法 JSON-RPC 在 Bearer 校验之前就返回，
    无令牌的 `notifications/initialized` 能拿到 202 —— AC-AI-15 的旁路。
    这些用例把每条早退路径都钉在「401 + 一条匿名 denied 审计」上。
    """

    @staticmethod
    def _make_token(db) -> str:
        plaintext, _ = ai_mcp_tokens.create_token(
            db, owner_admin_id=1, scope="sources:read"
        )
        return plaintext

    def test_a_notification_without_a_token_is_401_and_audited(self) -> None:
        raw = b'{"jsonrpc":"2.0","method":"notifications/initialized"}'
        with sqlite_session() as db:
            response = mcp_module._handle_payload(db, None, raw)
            self.assertEqual(response.status_code, 401)
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.status, "denied")
            self.assertEqual(
                event.token_prefix, ai_mcp_tokens.ANONYMOUS_TOKEN_PREFIX
            )

    def test_invalid_json_without_a_token_is_401_and_audited(self) -> None:
        with sqlite_session() as db:
            response = mcp_module._handle_payload(db, None, b"{not json")
            self.assertEqual(response.status_code, 401)
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.status, "denied")
            self.assertEqual(event.tool, mcp_module._UNKNOWN_METHOD_PLACEHOLDER)

    def test_an_anonymous_method_string_never_reaches_the_audit(self) -> None:
        """Q68/TA-AI-04：未认证请求体里的任意 method 字符串不得写入审计。

        旧实现把 method 截断成前 50 字符直接入库 —— 截断不是匿名化，等于给了
        匿名调用者一条往审计表写自选内容的通道。现在只有白名单内的协议方法名
        可以落库，其余一律固定占位。
        """

        sentinel = "SECRET-TOKEN-FRAGMENT/method"
        raw = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": sentinel, "params": {}}
        ).encode()
        with sqlite_session() as db:
            response = mcp_module._handle_payload(db, None, raw)
            self.assertEqual(response.status_code, 401)
            event = db.query(McpAuditEvent).one()
            self.assertEqual(event.status, "denied")
            self.assertEqual(
                event.tool, mcp_module._UNKNOWN_METHOD_PLACEHOLDER, "占位符之外一律不落库"
            )
            # 整张审计表里都找不到调用者自选的字符串。
            tools = [row.tool for row in db.query(McpAuditEvent).all()]
            self.assertTrue(
                all(sentinel not in tool for tool in tools), tools,
            )

    def test_an_anonymous_whitelisted_method_name_is_kept(self) -> None:
        """白名单内的协议方法名不含请求可控部分，落库是安全且有用的。"""

        raw = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call"}).encode()
        with sqlite_session() as db:
            response = mcp_module._handle_payload(db, None, raw)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(db.query(McpAuditEvent).one().tool, "tools/call")

    def test_an_authenticated_notification_is_still_202(self) -> None:
        raw = b'{"jsonrpc":"2.0","method":"notifications/initialized"}'
        with sqlite_session() as db:
            token = self._make_token(db)
            response = mcp_module._handle_payload(db, token, raw)
            self.assertEqual(response.status_code, 202)
            self.assertEqual(
                db.query(McpAuditEvent).count(), 0, "正常通知不是调用，不留审计"
            )

    def test_parse_error_after_auth_is_400_and_audited(self) -> None:
        with sqlite_session() as db:
            token = self._make_token(db)
            response = mcp_module._handle_payload(db, token, b"{not json")
            self.assertEqual(response.status_code, 400)
            self.assertEqual(payload_of(response)["error"]["code"], -32700)
            self.assertEqual(db.query(McpAuditEvent).one().status, "denied")

    def test_invalid_request_after_auth_is_400_and_audited(self) -> None:
        with sqlite_session() as db:
            token = self._make_token(db)
            response = mcp_module._handle_payload(db, token, b"[1,2,3]")
            self.assertEqual(response.status_code, 400)
            self.assertEqual(payload_of(response)["error"]["code"], -32600)
            self.assertEqual(db.query(McpAuditEvent).one().status, "denied")

    def test_non_object_params_get_invalid_params_and_audit(self) -> None:
        """Q63/RA-AI-05：`params` 是数组/字符串时必须是 -32602，而不是 AttributeError→500。"""

        with sqlite_session() as db:
            token = self._make_token(db)
            body = {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": ["not", "an", "object"],
            }
            response = mcp_module._handle_payload(db, token, json.dumps(body).encode())
            self.assertEqual(payload_of(response)["error"]["code"], -32602)
            self.assertEqual(db.query(McpAuditEvent).one().status, "denied")

    def test_missing_params_still_reaches_dispatch(self) -> None:
        """params 缺省与 `{}` 等价：未知工具照常 -32601，不炸、不 500。"""

        with sqlite_session() as db:
            token = self._make_token(db)
            body = {"jsonrpc": "2.0", "id": 6, "method": "tools/call"}
            response = mcp_module._handle_payload(db, token, json.dumps(body).encode())
            self.assertEqual(payload_of(response)["error"]["code"], -32601)

    def test_a_garbage_bank_id_is_a_tool_input_error_not_a_500(self) -> None:
        """Q63/RA-AI-05：缺失/非数字的 `bank_id` → 结构化 INVALID_INPUT + error 审计。

        旧代码的 `int(bank_id)` 会抛 TypeError/ValueError 穿透捕获变 500，
        且审计发生在异常之前 —— 调用痕迹完全消失。
        """

        with sqlite_session() as db:
            token = self._make_token(db)
            cases = (
                {},
                {"bank_id": "十二"},
                {"bank_id": None},
                {"bank_id": True},
            )
            for arguments in cases:
                body = {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {"name": "get_bank_ai_context", "arguments": arguments},
                }
                with self.subTest(arguments=arguments):
                    response = mcp_module._handle_payload(
                        db, token, json.dumps(body).encode()
                    )
                    self.assertEqual(response.status_code, 200)
                    result = payload_of(response)["result"]
                    self.assertTrue(result["isError"])
                    self.assertEqual(
                        result["structuredContent"]["error"]["code"], "INVALID_INPUT"
                    )
            events = db.query(McpAuditEvent).all()
            self.assertEqual(len(events), len(cases))
            self.assertTrue(all(event.status == "error" for event in events))

    def test_an_unexpected_tool_exception_is_structured_and_audited(self) -> None:
        """工具层漏网的异常也要变成 isError 结果 + error 审计，而不是未审计的 500。"""

        from unittest import mock

        from app.services import ai_mcp_tools

        with sqlite_session() as db:
            token = self._make_token(db)
            body = {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {
                    "name": "resolve_bank",
                    "arguments": {"name_or_id": "x"},
                },
            }
            with mock.patch.object(
                ai_mcp_tools, "resolve_bank", side_effect=RuntimeError("boom")
            ):
                response = mcp_module._handle_payload(db, token, json.dumps(body).encode())
            result = payload_of(response)["result"]
            self.assertTrue(result["isError"])
            self.assertEqual(
                result["structuredContent"]["error"]["code"], "INTERNAL_ERROR"
            )
            self.assertNotIn("boom", json.dumps(payload_of(response)))
            self.assertEqual(db.query(McpAuditEvent).one().status, "error")


def _iter_routes(routes):
    """递归展开 app.routes：include_router 会包一层 `_IncludedRouter`，
    真实 APIRoute 在其 `original_router.routes` 里（P1 就踩过，这里直接按
    已知结构递归）。"""

    for route in routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            yield from _iter_routes(original.routes)
        else:
            yield route


class RouterStructureTests(unittest.TestCase):
    """路由与闸门的挂接关系（不启服务器，直接看 app.routes）。"""

    def _route(self, path: str):
        from app.main import app

        def match(route_path: str | None) -> bool:
            # 嵌套在 _IncludedRouter 里的 APIRoute 是模块相对路径
            # （"/mcp-tokens"），顶层才带 "/api/v1" 前缀 —— 两种都认。
            return route_path in (path, path.replace("/api/v1", "", 1))

        matches = [
            r for r in _iter_routes(app.routes) if match(getattr(r, "path", None))
        ]
        self.assertGreaterEqual(
            len(matches), 1, f"路由 {path} 应至少注册一次"
        )
        return matches[0]

    def test_mcp_route_is_registered_with_gate(self) -> None:
        route = self._route("/mcp")
        self.assertEqual(route.methods, {"POST"})
        dep_names = {d.dependency.__name__ for d in route.dependencies}
        self.assertIn("require_mcp_enabled", dep_names)

    def test_token_routes_are_registered_with_gate(self) -> None:
        route = self._route("/api/v1/mcp-tokens")
        dep_names = {d.dependency.__name__ for d in route.dependencies}
        self.assertIn("require_mcp_enabled", dep_names)
        # require_admin 挂在各端点的参数签名上（不在 router 级），从 dependant 里找。
        param_dep_names = {
            getattr(d.call, "__name__", "")
            for d in route.dependant.dependencies
        }
        self.assertIn("require_admin", param_dep_names)

    def test_mcp_route_is_outside_api_v1_prefix(self) -> None:
        """§10.1：端点就是 /mcp，不带 /api/v1 前缀。"""

        self._route("/mcp")  # 存在即证明；路径本身无前缀

    def test_mcp_gate_returns_503_when_disabled(self) -> None:
        """`MCP_ENABLED=false` 时闸门抛 503（`ai_switch_off_smoke.sh` 的路径清单
        沿用 P1 的 5 条资料库路径，MCP 路径的关闸拦截在这里钉住）。"""

        import unittest.mock

        from app.core.config import settings
        from app.core.features import require_mcp_enabled

        with unittest.mock.patch.object(settings, "MCP_ENABLED", False):
            with self.assertRaises(HTTPException) as ctx:
                require_mcp_enabled()
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(ctx.exception.detail["code"], "FEATURE_DISABLED")
        self.assertEqual(ctx.exception.detail["context"]["setting"], "MCP_ENABLED")



class SubmitSchemaSelfDescriptionTests(unittest.TestCase):
    """Q126：`submit_audit_proposals` 的 inputSchema 必须自描述元素级契约
    —— Agent 不再需要读源码就能拼出合法载荷：条目键、candidate 内嵌的
    base_question_hash、citations 的 chunk_id/excerpt、options 的双形态
    读写口径都要能在 schema 里找到。"""

    @staticmethod
    def _submit_schema() -> dict:
        tool = next(
            t for t in mcp_module.TOOL_DEFINITIONS
            if t["name"] == "submit_audit_proposals"
        )
        return tool["inputSchema"]

    def _property_names(self, node: object) -> set[str]:
        found: set[str] = set()
        if isinstance(node, dict):
            props = node.get("properties")
            if isinstance(props, dict):
                found |= set(props)
            for value in node.values():
                found |= self._property_names(value)
        elif isinstance(node, list):
            for value in node:
                found |= self._property_names(value)
        return found

    def test_key_contract_names_are_findable_in_schema(self) -> None:
        schema = self._submit_schema()
        self.assertLessEqual(
            {"base_question_hash", "idempotency_key", "excerpt", "chunk_id"},
            self._property_names(schema),
            "关键契约名（幂等键/基线哈希/摘录）必须能在 schema 中找到",
        )

    def test_item_schema_requires_question_kind_and_item_key(self) -> None:
        items = self._submit_schema()["properties"]["items"]
        self.assertEqual(items["type"], "array")
        item_schema = items["items"]
        self.assertEqual(
            item_schema["required"], ["question_id", "kind", "idempotency_key"]
        )
        self.assertIn("idempotency_key", item_schema["properties"])
        self.assertIn("citations", item_schema["properties"])
        self.assertIn("candidate", item_schema["properties"])

    def test_candidate_schema_pins_base_hash_inside_candidate(self) -> None:
        candidate = (
            self._submit_schema()["properties"]["items"]["items"]
            ["properties"]["candidate"]
        )
        self.assertEqual(candidate["required"], ["base_question_hash", "after"])
        self.assertIn("base_question_hash", candidate["properties"])
        self.assertIn("base_question_hash", candidate["description"],
                      "必须写明 base_question_hash 要嵌在 candidate 内部")
        after = candidate["properties"]["after"]
        self.assertFalse(after["additionalProperties"])
        self.assertLessEqual(
            {"content", "options", "answer", "explanation", "tags"},
            set(after["properties"]),
        )

    def test_options_schema_documents_both_shapes_and_write_read_contract(self) -> None:
        after = (
            self._submit_schema()["properties"]["items"]["items"]
            ["properties"]["candidate"]["properties"]["after"]
        )
        options = after["properties"]["options"]
        self.assertEqual(set(options["type"]), {"object", "array"})
        self.assertIn("list", options["description"])
        self.assertIn("dict", options["description"])
        self.assertIn("字母键", options["description"])
        self.assertIn("落库保持提交形态", options["description"])

    def test_citation_schema_pins_excerpt_names_and_error_codes(self) -> None:
        citations = (
            self._submit_schema()["properties"]["items"]["items"]
            ["properties"]["citations"]
        )
        self.assertIn("chunk_id", citations["items"]["required"])
        self.assertIn("excerpt", citations["items"]["properties"])
        for code in (
            "CITATION_EXCERPT_EMPTY",
            "CITATION_EXCERPT_MISMATCH",
            "CITATION_OUT_OF_SNAPSHOT",
            "CITATION_IRRELEVANT",
        ):
            self.assertIn(code, citations["description"])
        self.assertIn("不证明支持结论", citations["description"])

    def test_tool_description_explains_batch_error_vs_item_results(self) -> None:
        tool = next(
            t for t in mcp_module.TOOL_DEFINITIONS
            if t["name"] == "submit_audit_proposals"
        )
        self.assertIn("results[]", tool["description"])
        self.assertIn("顶层", tool["description"])
        self.assertIn("CITATION_IRRELEVANT", tool["description"])



class Q133ContractSelfDescriptionTests(unittest.TestCase):
    """Q133：第二轮仿真实测发现的契约缺口。

    - `validate_question_candidate` 的 candidate/citations 不再是空壳，
      且与 submit 共用同一份元素契约；
    - `citations.items.required` 补齐 `excerpt`（schema 与描述一致）；
    - `answer` 形态、`after` 允许部分字段、`kind` 边界、`limit`/`page_size`
      关系、`finish.summary` 回显、`chunk_ids` 非空都要能从 schema 读到。
    """

    @staticmethod
    def _tool(name: str) -> dict:
        return next(t for t in mcp_module.TOOL_DEFINITIONS if t["name"] == name)

    def _item_properties(self) -> dict:
        return (
            self._tool("submit_audit_proposals")["inputSchema"]
            ["properties"]["items"]["items"]["properties"]
        )

    def test_validate_inlines_candidate_and_citations(self) -> None:
        schema = self._tool("validate_question_candidate")["inputSchema"]
        candidate = schema["properties"]["candidate"]
        self.assertEqual(candidate["required"], ["base_question_hash", "after"])
        self.assertIn("after", candidate["properties"])
        citations = schema["properties"]["citations"]
        self.assertEqual(citations["type"], "array")
        self.assertIn("items", citations)
        self.assertEqual(citations["items"]["required"], ["chunk_id", "excerpt"])

    def test_validate_and_submit_share_the_same_element_contract(self) -> None:
        """两处必须是**同一份**定义，而不是两份逐渐漂移的拷贝。"""

        item = self._item_properties()
        validate = self._tool("validate_question_candidate")["inputSchema"]["properties"]
        self.assertIs(validate["candidate"], item["candidate"])
        self.assertIs(validate["citations"], item["citations"])

    def test_citation_requires_excerpt_and_defines_ellipsis(self) -> None:
        citations = self._item_properties()["citations"]
        self.assertIn("excerpt", citations["items"]["required"])
        excerpt = citations["items"]["properties"]["excerpt"]
        self.assertIn("必填", excerpt["description"])
        self.assertIn("…", excerpt["description"])
        self.assertIn("不支持 `...`", excerpt["description"])

    def test_answer_form_is_documented(self) -> None:
        answer = (
            self._item_properties()["candidate"]["properties"]["after"]
            ["properties"]["answer"]
        )
        self.assertIn("选项原文", answer["description"])
        self.assertIn("对", answer["description"])
        self.assertIn("错", answer["description"])

    def test_after_accepts_partial_payload(self) -> None:
        after = (
            self._item_properties()["candidate"]["properties"]["after"]
        )
        self.assertEqual(after["minProperties"], 1)
        self.assertIn("只传", after["description"])

    def test_kind_enum_documents_boundary(self) -> None:
        kind = self._item_properties()["kind"]
        for name in ("answer_fix", "factual_fix", "suspected_issue"):
            self.assertIn(name, kind["description"])

    def test_page_limit_is_bounded_by_page_size(self) -> None:
        limit = self._tool("get_audit_page")["inputSchema"]["properties"]["limit"]
        self.assertIn("page_size", limit["description"])
        page_size = (
            self._tool("start_bank_audit")["inputSchema"]["properties"]["page_size"]
        )
        self.assertIn("limit", page_size["description"])

    def test_finish_summary_declares_echo(self) -> None:
        summary = (
            self._tool("finish_bank_audit")["inputSchema"]["properties"]["summary"]
        )
        self.assertIn("回显", summary["description"])

    def test_chunk_ids_require_non_empty_list(self) -> None:
        chunk_ids = (
            self._tool("read_source_chunks")["inputSchema"]["properties"]["chunk_ids"]
        )
        self.assertEqual(chunk_ids["minItems"], 1)

    def test_search_documents_degradation_and_envelope(self) -> None:
        tool = self._tool("search_bank_sources")
        self.assertIn("unavailable", tool["description"])
        self.assertIn("英文", tool["description"])
        mode = tool["inputSchema"]["properties"]["mode"]
        self.assertIn("degraded", mode["description"])

    def test_idempotency_key_scopes_are_documented(self) -> None:
        props = self._tool("submit_audit_proposals")["inputSchema"]["properties"]
        batch = props["idempotency_key"]["description"]
        self.assertIn("独立", batch)
        self.assertIn("原样返回", batch)
        item = props["items"]["items"]["properties"]["idempotency_key"]
        self.assertIn("独立", item["description"])


if __name__ == "__main__":
    unittest.main()
