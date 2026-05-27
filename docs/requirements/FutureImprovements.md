# 后续优化需求池

本文档记录局域网考试练习系统的后续优化方向，供后续 AI 或人工开发按单任务拆分实现。

---

## 状态

截至 2026-05-25，初始规划的全部 11 项 P0/P1/P2 任务已开发完成（详见 `docs/requirements/ExamPracticeSystem.md` §9 已归档优化任务）。

已实现的额外功能（来自后续需求）：
- 答案解析与题目评论（2026-05-25）

本文档将留空作为后续新需求的模板，有新需求时按以下格式追加：

```markdown
### 任务标题
**目标**：一句话说明。

**建议等级**：L1 | L2 | L3

**范围**：
- 具体实现范围清单

**验收标准**：
- AC-xxx-1：...

**状态**：待开发 / 进行中 / 已完成（YYYY-MM-DD）
```

---

---

## 新增待解决问题（2026-05-26 汇总）

### Q1: 导入答案字母适配导致 XLSX 导入整型错误
**现象**：用户 `题目样例.xlsx` 导入报 `invalid input syntax for type integer: "9月底"`（表=None，列=None）。
**诊断**：
- 根因一（已修复）：`_normalize_answer` 中 `multiple` 类型使用 `re.fullmatch(r"[A-Za-z]+", cleaned)` 会将纯字母文本答案（如 "MySQLPostgreSQL"）误判为字母编号进行转换
- 根因二（确认中）：SQL 上下文显示 `'9月底'` 出现在 answer/TEXT 位置，但触发 `p4::INTEGER` 报错。`table=None, column=None` 指明错误发生在 VALUES 类型推断层
- 复现结论：在 `postgres:16-alpine` + `SQLAlchemy 2.0.36` + `psycopg2 2.9.10` 环境中，用 500 行含 `"9月底"` 答案的大批量导入无法重现该错误。推测为用户特定 XLSX 数据（含整型字段的列、未覆盖列映射等）触发 PostgreSQL VALUES 类型推断不一致
**修复**：
- `_normalize_answer`：`multiple` 正则收紧为 `r"[A-Z]+"`，只匹配纯大写字母组合（已提交 0643741）
- DataError handler：输出完整 SQL 语句和参数（已提交 0643741）
- 选项排序一致性：构造函数使用 `sorted(option_*)` 提取选项，与 `_get_options` 一致（2026-05-26）
- Question 构造函数显式传入 `score=1`（2026-05-26）
- exam 创建提交纳入 `try/except DataError` 保护（2026-05-26）
- pre-commit 逐题 debug 日志（2026-05-26）
- Excel 单元格类型防御：导入时统一将题型/题干/答案/选项/标签转为字符串，忽略空表头列，跳过 XLSX 空数据行，避免数字/日期单元格触发 `.strip()`/`.split()` 500（2026-05-27）
**状态**：防御性修复已应用（2026-05-27）。当前判断：Excel 表格样式不是直接原因，风险更可能来自单元格值类型、空表头列或列映射覆盖。

### Q2: `difficulty` 列已清理
**背景**：`difficulty` 已从 Python 模型移除，数据库表仍存在该列（server_default=1）。
**操作**：已创建 `alembic/versions/009_drop_difficulty_from_questions.py`，重启后自动执行 `alembic upgrade head` 即可清除。
**命令**：
```bash
docker compose restart backend  # 自动执行迁移
```

### Q3: 优化 `.gitignore` 排除导入测试文件
**建议**：在 `.gitignore` 中加入 `题目样例*` 或 `scripts/*.xlsx`，避免测试文件被提交。

### Q4: 内网迁移文档
**建议**：在 `docs/DEVELOPMENT.md` 中补充 migration_package 使用说明，包括：
1. 拷贝 migration_package 到内网机器
2. `docker load -i *.tar`
3. `tar xf exam-system-source.tar`
4. `docker compose up -d`
5. （可选）`.\scripts\restore.ps1` 恢复数据库

---

最后更新：2026-05-27
