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

### Q1: 定位并修复 XLSX 导入整型错误
**现象**：用户 `题目样例.xlsx` 导入报 `invalid input syntax for type integer: "9月底"`。
**诊断**：增强错误信息已部署，待用户重新导入确认具体表/列。
**建议方案**：
- 确认具体报错列后修复（可能是列映射误写入 score，或 `_normalize_answer` 副作用）
- 修复后创建 Alembic 迁移 009 清理 `difficulty` 残存列

### Q2: 创建迁移删除 `difficulty` 列
**背景**：`difficulty` 已从 Python 模型移除，但数据库表仍存在该列（server_default=1）。
**影响**：模型-库表不一致，但功能不受影响。
**命令**：
```bash
cd backend
.venv\Scripts\activate
alembic revision --autogenerate -m "drop difficulty from questions"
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

最后更新：2026-05-26
