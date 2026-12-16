"""CORS 必须向浏览器暴露分页总数头。

缺陷背景：前端练习/背题配置页用 `x-total-count` 决定「题目数量」滑块上限。
浏览器的 CORS 默认不暴露非安全列表里的响应头，后端若不在
`Access-Control-Expose-Headers` 里声明，前端读到的永远是 undefined —— 表现为
「题目数量」恒为 1 题、练习一次只能练 1 道题。
"""

from __future__ import annotations

import unittest

from starlette.middleware.cors import CORSMiddleware

from app.main import app


class CorsExposeHeadersTests(unittest.TestCase):
    def _cors_options(self) -> dict:
        for middleware in app.user_middleware:
            if middleware.cls is CORSMiddleware:
                return dict(middleware.kwargs)
        raise AssertionError("应用没有注册 CORSMiddleware")

    def test_total_count_header_is_exposed(self) -> None:
        exposed = self._cors_options().get("expose_headers") or []
        self.assertIn("x-total-count", exposed)
