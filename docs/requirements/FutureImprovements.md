# 后续优化需求池

本文档记录局域网考试练习系统的后续优化方向，供后续 AI 或人工开发按单任务拆分实现。

---

## 状态

截至 2026-05-29，系统无已知未解决问题。

有新需求时按以下格式追加：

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

### 知识补充支持图片上传
**目标**：用户提交知识补充时，支持粘贴/拖拽上传图片，Markdown 中嵌入本地服务器图片，避免外部图床链接失效。

**建议等级**：L2

**范围**：
- 后端：新增 `POST /upload/image` 文件上传接口，返回 `/uploads/uuid_filename` 路径
- 后端：FastAPI 挂载 `StaticFiles` 提供 `/uploads` 静态文件访问
- 前端：`SupplementSubmit.vue` 中 `MdEditor` 配置 `onUploadImg` 回调对接上传接口
- 前端：`admin/Questions.vue` 中 `MdEditor` 同样配置 `onUploadImg`
- 数据库：无需迁移，`KnowledgeSupplement.content`（Text）和 `Question.explanation`（Text）已支持存储 Markdown 文本

**验收标准**：
- AC-1：用户在知识补充编辑器中粘贴图片，自动上传并插入 Markdown 图片语法
- AC-2：上传的图片通过 `/uploads/xxx` 可访问，不受外部链接失效影响
- AC-3：存量数据中的外部图片 URL 不受影响

**状态**：待开发

---

最后更新：2026-05-29
