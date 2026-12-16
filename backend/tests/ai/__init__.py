"""AI 测试支撑代码（不属于产品代码，不会被应用导入）。

- `guard.py`   —— 测试环境隔离守卫（回环主机、专用库名、非生产存储根）
- `storage.py` —— 文件存储临时根与清理机制

设计上保持纯 unittest 风格：本仓库同时跑 pytest 与 unittest 两条车道，
测试模块用 `unittest.TestCase` 写，两边都能收集到。
"""
