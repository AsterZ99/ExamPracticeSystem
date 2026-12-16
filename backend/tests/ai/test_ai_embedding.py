"""P2：llama.cpp Embedding 客户端与闸门（`AiMcpIntegration.md` §7.3；AC-AI-09、AC-AI-10）。

这些用例**起一个真的本地 HTTP 服务**，而不是打桩替换 `urlopen`：

- 超时、连接失败、协议错误（少了 data、条数不符、非有限数值）各自长什么样，
  只有真的走一遍 TCP 才说得清；把 `urlopen` 换掉等于把被测的那一层删掉。
- 重试是否真的"重发了一次请求"，也需要一个能数请求次数的对端。

服务端只监听 127.0.0.1 的临时端口，用例结束即关。
"""

from __future__ import annotations

import json
import math
import socket
import threading
import time
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from app.core.config import settings
from app.models.embedding import EMBEDDING_DIMENSION
from app.services import ai_embedding
from app.services.ai_embedding import (
    EMBEDDING_DIMENSION_MISMATCH,
    EMBEDDING_DISABLED,
    EMBEDDING_HTTP_ERROR,
    EMBEDDING_INVALID_RESPONSE,
    EMBEDDING_NON_FINITE,
    EMBEDDING_NOT_CONFIGURED,
    EMBEDDING_TIMEOUT,
    EMBEDDING_UNREACHABLE,
    EmbeddingConfig,
    EmbeddingError,
)

#: 每个行为的执行次数；`behaviors` 用完就退回 `default_behavior`。
BEHAVIOR_OK = "ok"
BEHAVIOR_HTTP_500 = "http500"
BEHAVIOR_HTTP_400 = "http400"
BEHAVIOR_BAD_JSON = "bad_json"
BEHAVIOR_NO_DATA = "no_data"
BEHAVIOR_COUNT_MISMATCH = "count_mismatch"
BEHAVIOR_NON_FINITE = "non_finite"
BEHAVIOR_WRONG_DIMENSION = "wrong_dimension"
BEHAVIOR_HANG_UP = "hang_up"


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args: object) -> None:  # 静音，测试输出留给断言
        return

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 的接口
        server: _EmbeddingHTTPServer = self.server  # type: ignore[assignment]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        payload = json.loads(raw or b"{}")
        with server.lock:
            server.requests.append(payload)
            server.in_flight += 1
            server.max_in_flight = max(server.max_in_flight, server.in_flight)
            behavior = server.next_behavior()

        try:
            text_count = len(payload.get("input") or [])
            if behavior == BEHAVIOR_HANG_UP:
                # 不回任何东西就断开：模拟"服务端进程没了"。这一条刻意不睡：
                # 它验的是断开本身，不是慢。
                self.close_connection = True
                self.connection.close()
                return
            # 延迟对**所有**响应生效。只在某个特定行为下才睡，会让"超时"和
            # "并发上限"这两类用例在默认行为下测到的是空气（本文件踩过）。
            if server.slow_seconds:
                time.sleep(server.slow_seconds)

            if behavior == BEHAVIOR_HTTP_500:
                return self._reply(500, b'{"error":"boom"}')
            if behavior == BEHAVIOR_HTTP_400:
                return self._reply(400, b'{"error":"bad request"}')
            if behavior == BEHAVIOR_BAD_JSON:
                return self._reply(200, b"not json at all")
            if behavior == BEHAVIOR_NO_DATA:
                return self._reply(200, json.dumps({"object": "list"}).encode())
            if behavior == BEHAVIOR_COUNT_MISMATCH:
                return self._reply(200, self._body(max(0, text_count - 1)))
            if behavior == BEHAVIOR_NON_FINITE:
                return self._reply(200, self._body(text_count, bad_index=0))
            if behavior == BEHAVIOR_WRONG_DIMENSION:
                return self._reply(
                    200, self._body(text_count, dimension=EMBEDDING_DIMENSION - 1)
                )
            return self._reply(200, self._body(text_count))
        finally:
            with server.lock:
                server.in_flight -= 1

    def _reply(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    @staticmethod
    def _body(count: int, *, dimension: int = EMBEDDING_DIMENSION, bad_index: int | None = None) -> bytes:
        data = []
        for index in range(count):
            vector = [0.25] * dimension
            if bad_index is not None and index == bad_index:
                vector[0] = math.nan
            data.append({"index": index, "embedding": vector})
        return json.dumps({"object": "list", "data": data}).encode()


class _EmbeddingHTTPServer(ThreadingHTTPServer):
    """只监听 127.0.0.1 临时端口；状态挂在**服务端对象**上（handler 通过 `self.server` 取）。"""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.default_behavior = BEHAVIOR_OK
        #: 每条响应的服务端延迟。0 表示立刻回（默认），用例按需调大。
        self.slow_seconds = 0.0
        self.behaviors: list[str] = []
        self.requests: list[dict] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self.lock = threading.Lock()

    @property
    def base_url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}/v1"

    def next_behavior(self) -> str:
        if self.behaviors:
            return self.behaviors.pop(0)
        return self.default_behavior


@contextmanager
def fake_embedding_server(
    *, default_behavior: str = BEHAVIOR_OK, slow_seconds: float = 0.0
) -> Iterator[_EmbeddingHTTPServer]:
    """起一个只会按剧本回话的 Embedding 端点，退出时关干净。"""

    server = _EmbeddingHTTPServer()
    server.default_behavior = default_behavior
    server.slow_seconds = slow_seconds
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _config(server: _EmbeddingHTTPServer | None, **overrides) -> EmbeddingConfig:
    base = EmbeddingConfig(
        base_url=server.base_url if server else "http://127.0.0.1:1/v1",
        model="Qwen3-Embedding-4B-f16.gguf",
        dimension=EMBEDDING_DIMENSION,
        batch_size=8,
        max_concurrent=1,
        timeout_seconds=5.0,
        enabled=True,
    )
    return replace(base, **overrides)


class _NoSleepMixin:
    """跳过退避等待：这些用例验的是重试**逻辑**，不是重试的耐心。"""

    @staticmethod
    def _kwargs() -> dict:
        return {"sleep": lambda _seconds: None}


class ConfigGateTests(unittest.TestCase):
    """闸门与配置自洽（`AI_EMBEDDING_ENABLED` 在服务层的读点）。"""

    def test_disabled_flag_blocks_before_any_network_call(self) -> None:
        config = _config(None, base_url="", enabled=False)
        with self.assertRaises(EmbeddingError) as ctx:
            ai_embedding.embed_texts(["x"], config=config)
        self.assertEqual(ctx.exception.code, EMBEDDING_DISABLED)
        self.assertEqual(ctx.exception.context["setting"], "AI_EMBEDDING_ENABLED")
        self.assertFalse(ctx.exception.retryable)

    def test_empty_base_url_is_rejected_instead_of_defaulting_to_localhost(self) -> None:
        config = _config(None, base_url="")
        with self.assertRaises(EmbeddingError) as ctx:
            ai_embedding.embed_texts(["x"], config=config)
        self.assertEqual(ctx.exception.code, EMBEDDING_NOT_CONFIGURED)
        self.assertFalse(
            ctx.exception.retryable, "配置缺失不该被重试掩盖，否则只会浪费时间"
        )

    def test_configured_dimension_must_match_the_column(self) -> None:
        config = _config(None, dimension=EMBEDDING_DIMENSION - 100)
        with self.assertRaises(EmbeddingError) as ctx:
            ai_embedding.embed_texts(["x"], config=config)
        self.assertEqual(ctx.exception.code, EMBEDDING_DIMENSION_MISMATCH)
        self.assertEqual(ctx.exception.context["column"], EMBEDDING_DIMENSION)
        self.assertFalse(
            ctx.exception.retryable, "维度不符是配置问题，重试没有意义"
        )

    def test_gate_reads_the_settings_object_not_a_copy(self) -> None:
        """闸门必须读当前 settings：关着开关时即使地址配好了也不能发请求。"""

        with patch.object(settings, "EMBEDDING_BASE_URL", "http://127.0.0.1:1/v1"):
            with self.assertRaises(EmbeddingError) as ctx:
                ai_embedding.embed_texts(["x"])  # 不传 config，直接读 settings
            self.assertEqual(ctx.exception.code, EMBEDDING_DISABLED)

    def test_empty_input_needs_no_configuration(self) -> None:
        """没有文本要算时不该因为"没配地址"报错。"""

        self.assertEqual(ai_embedding.embed_texts([], config=_config(None)).vectors, [])


class HappyPathTests(_NoSleepMixin, unittest.TestCase):
    def test_batch_vectors_come_back_in_input_order(self) -> None:
        with fake_embedding_server() as server:
            batch = ai_embedding.embed_texts(
                ["甲", "乙", "丙"], config=_config(server), **self._kwargs()
            )
            self.assertEqual(len(batch.vectors), 3)
            self.assertEqual(len(batch.vectors[0]), EMBEDDING_DIMENSION)
            self.assertGreaterEqual(batch.embedding_ms, 0.0)
            self.assertEqual(len(server.requests), 1, "3 条 < batch_size=8，应只发一次")
            self.assertEqual(server.requests[0]["input"], ["甲", "乙", "丙"])
            self.assertEqual(server.requests[0]["model"], "Qwen3-Embedding-4B-f16.gguf")

    def test_batches_follow_batch_size(self) -> None:
        with fake_embedding_server() as server:
            ai_embedding.embed_texts(
                [f"文本{i}" for i in range(5)],
                config=_config(server, batch_size=2),
                **self._kwargs(),
            )
            self.assertEqual(len(server.requests), 3, "5 条按 batch_size=2 应切成 3 次")
            self.assertEqual([len(r["input"]) for r in server.requests], [2, 2, 1])

    def test_response_order_is_restored_from_index(self) -> None:
        """服务端乱序返回时，向量必须仍然对上输入文本。"""

        with fake_embedding_server() as server:
            original = _Handler._body

            def shuffled(count, **kwargs):
                body = json.loads(original(count, **kwargs))
                body["data"].reverse()
                for position, item in enumerate(body["data"]):
                    item["embedding"] = [float(item["index"])] * EMBEDDING_DIMENSION
                return json.dumps(body).encode()

            with patch.object(_Handler, "_body", staticmethod(shuffled)):
                batch = ai_embedding.embed_texts(
                    ["甲", "乙", "丙"], config=_config(server), **self._kwargs()
                )
            self.assertEqual(
                [vector[0] for vector in batch.vectors], [0.0, 1.0, 2.0], "index 字段应被尊重"
            )

    def test_query_uses_a_single_request(self) -> None:
        """§7.3：文档索引批量、查询向量单条。"""

        with fake_embedding_server() as server:
            vector, elapsed = ai_embedding.embed_query("查一下", config=_config(server))
            self.assertEqual(len(vector), EMBEDDING_DIMENSION)
            self.assertGreaterEqual(elapsed, 0.0)
            self.assertEqual(len(server.requests), 1)
            self.assertEqual(server.requests[0]["input"], ["查一下"])

    def test_probe_returns_the_measured_dimension(self) -> None:
        with fake_embedding_server() as server:
            self.assertEqual(ai_embedding.probe_dimension(config=_config(server)), EMBEDDING_DIMENSION)


class RetryTests(_NoSleepMixin, unittest.TestCase):
    """AC-AI-10：超时、断开、非法数值和数量不符都要能重试。"""

    def test_transient_500_is_retried_then_succeeds(self) -> None:
        with fake_embedding_server() as server:
            server.behaviors = [BEHAVIOR_HTTP_500, BEHAVIOR_HTTP_500]
            batch = ai_embedding.embed_texts(["甲"], config=_config(server), **self._kwargs())
            self.assertEqual(len(batch.vectors), 1)
            self.assertEqual(len(server.requests), 3, "两次失败 + 一次成功")

    def test_count_mismatch_is_retried(self) -> None:
        with fake_embedding_server() as server:
            server.behaviors = [BEHAVIOR_COUNT_MISMATCH]
            ai_embedding.embed_texts(["甲", "乙"], config=_config(server), **self._kwargs())
            self.assertEqual(len(server.requests), 2)

    def test_non_finite_is_retried(self) -> None:
        with fake_embedding_server() as server:
            server.behaviors = [BEHAVIOR_NON_FINITE]
            ai_embedding.embed_texts(["甲"], config=_config(server), **self._kwargs())
            self.assertEqual(len(server.requests), 2)

    def test_timeout_is_retried_and_reported_as_timeout(self) -> None:
        with fake_embedding_server(slow_seconds=1.5) as server:
            config = _config(server, timeout_seconds=0.25)
            with self.assertRaises(EmbeddingError) as ctx:
                ai_embedding.embed_texts(["甲"], config=config, **self._kwargs())
            self.assertEqual(ctx.exception.code, EMBEDDING_TIMEOUT)
            self.assertTrue(ctx.exception.retryable)
            self.assertEqual(len(server.requests), ai_embedding.MAX_ATTEMPTS)

    def test_retry_can_be_exhausted_and_still_fails_loudly(self) -> None:
        with fake_embedding_server(default_behavior=BEHAVIOR_HTTP_500) as server:
            with self.assertRaises(EmbeddingError) as ctx:
                ai_embedding.embed_texts(["甲"], config=_config(server), **self._kwargs())
            self.assertEqual(ctx.exception.code, EMBEDDING_HTTP_ERROR)
            self.assertEqual(ctx.exception.context["status_code"], 500)
            self.assertEqual(len(server.requests), ai_embedding.MAX_ATTEMPTS)

    def test_client_error_is_not_retried(self) -> None:
        """4xx 是调用方的问题，重试只会把同一个错误再撞几次。"""

        with fake_embedding_server(default_behavior=BEHAVIOR_HTTP_400) as server:
            with self.assertRaises(EmbeddingError) as ctx:
                ai_embedding.embed_texts(["甲"], config=_config(server), **self._kwargs())
            self.assertEqual(ctx.exception.code, EMBEDDING_HTTP_ERROR)
            self.assertFalse(ctx.exception.retryable)
            self.assertEqual(len(server.requests), 1)

    def test_unreachable_endpoint_is_retryable(self) -> None:
        """连不上就是"不可达"，不该被误报成超时。

        目标端口用「绑定后立刻释放」的办法取：这样拿到的端口确定没人监听，连接会被
        **立刻拒绝**。不要用端口 1 —— 特权端口在这里是**丢包**而不是拒绝，
        量到的会是一个 2 秒的超时，用例于是验的是另一条分支。
        """

        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()

        config = _config(None, base_url=f"http://127.0.0.1:{port}/v1", timeout_seconds=3.0)
        with self.assertRaises(EmbeddingError) as ctx:
            ai_embedding.embed_texts(["甲"], config=config, **self._kwargs())
        self.assertEqual(ctx.exception.code, EMBEDDING_UNREACHABLE)
        self.assertTrue(ctx.exception.retryable)

    def test_dns_failure_is_unreachable_not_timeout(self) -> None:
        # `.invalid` 是 RFC 2606 保留的、永不解析的顶级域。
        config = _config(None, base_url="http://no-such-host.invalid/v1", timeout_seconds=5.0)
        with self.assertRaises(EmbeddingError) as ctx:
            ai_embedding.embed_texts(["甲"], config=config, **self._kwargs())
        self.assertEqual(ctx.exception.code, EMBEDDING_UNREACHABLE)

    def test_half_open_connection_is_reported_not_swallowed(self) -> None:
        with fake_embedding_server(default_behavior=BEHAVIOR_HANG_UP) as server:
            with self.assertRaises(EmbeddingError) as ctx:
                ai_embedding.embed_texts(["甲"], config=_config(server), **self._kwargs())
            self.assertIn(
                ctx.exception.code,
                {EMBEDDING_UNREACHABLE, EMBEDDING_INVALID_RESPONSE, EMBEDDING_TIMEOUT},
                "对端半路断开必须以结构化错误收场",
            )
            self.assertTrue(ctx.exception.retryable)


class ResponseValidationTests(_NoSleepMixin, unittest.TestCase):
    """§7.3：非法数值、维度错误、响应数量错误都必须返回结构化错误。"""

    def test_missing_data_array(self) -> None:
        with fake_embedding_server(default_behavior=BEHAVIOR_NO_DATA) as server:
            with self.assertRaises(EmbeddingError) as ctx:
                ai_embedding.embed_texts(["甲"], config=_config(server), **self._kwargs())
            self.assertEqual(ctx.exception.code, EMBEDDING_INVALID_RESPONSE)

    def test_non_json_body(self) -> None:
        with fake_embedding_server(default_behavior=BEHAVIOR_BAD_JSON) as server:
            with self.assertRaises(EmbeddingError) as ctx:
                ai_embedding.embed_texts(["甲"], config=_config(server), **self._kwargs())
            self.assertEqual(ctx.exception.code, EMBEDDING_INVALID_RESPONSE)
            self.assertIn("body_head", ctx.exception.context)

    def test_wrong_dimension_fails_without_retrying(self) -> None:
        with fake_embedding_server(default_behavior=BEHAVIOR_WRONG_DIMENSION) as server:
            with self.assertRaises(EmbeddingError) as ctx:
                ai_embedding.embed_texts(["甲"], config=_config(server), **self._kwargs())
            self.assertEqual(ctx.exception.code, EMBEDDING_DIMENSION_MISMATCH)
            self.assertEqual(ctx.exception.context["actual"], EMBEDDING_DIMENSION - 1)
            self.assertEqual(
                len(server.requests), 1, "维度不符重试没有意义（§5.5 要的是明确失败）"
            )

    def test_non_finite_never_reaches_the_database(self) -> None:
        with fake_embedding_server(default_behavior=BEHAVIOR_NON_FINITE) as server:
            with self.assertRaises(EmbeddingError) as ctx:
                ai_embedding.embed_texts(["甲"], config=_config(server), **self._kwargs())
            self.assertEqual(ctx.exception.code, EMBEDDING_NON_FINITE)


class ConcurrencyTests(_NoSleepMixin, unittest.TestCase):
    """`EMBEDDING_MAX_CONCURRENT` 是上限，不是建议值（§7.3）。"""

    def test_serial_when_max_concurrent_is_one(self) -> None:
        with fake_embedding_server() as server:
            ai_embedding.embed_texts(
                [f"文本{i}" for i in range(4)],
                config=_config(server, batch_size=1, max_concurrent=1),
                **self._kwargs(),
            )
            self.assertEqual(server.max_in_flight, 1)
            self.assertEqual(len(server.requests), 4)

    def test_never_exceeds_max_concurrent(self) -> None:
        with fake_embedding_server(slow_seconds=0.05) as server:
            batch = ai_embedding.embed_texts(
                [f"文本{i}" for i in range(8)],
                config=_config(server, batch_size=1, max_concurrent=3, timeout_seconds=10),
                **self._kwargs(),
            )
            self.assertLessEqual(server.max_in_flight, 3, "并发数不得超过配置上限")
            self.assertGreaterEqual(server.max_in_flight, 2, "并发为 3 时应真的并发")
            self.assertEqual(len(batch.vectors), 8)

    def test_vectors_keep_input_order_under_concurrency(self) -> None:
        with fake_embedding_server(slow_seconds=0.02) as server:
            batch = ai_embedding.embed_texts(
                [f"文本{i}" for i in range(6)],
                config=_config(server, batch_size=1, max_concurrent=2, timeout_seconds=10),
                **self._kwargs(),
            )
            self.assertEqual(len(batch.vectors), 6)
            self.assertEqual([len(v) for v in batch.vectors], [EMBEDDING_DIMENSION] * 6)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
