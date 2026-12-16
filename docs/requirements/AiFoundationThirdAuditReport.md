# AI 基础建设第三轮审计报告

审计日期：2026-09-24  
分支与提交：`feature/ai-foundation`，`c3599792c410ee3d65a10604c5b001786dfd010e`  
对比基线：`36bb039`；前次报告：[AiFoundationReauditReport.md](AiFoundationReauditReport.md)  
问题台账：[FutureImprovements.md](FutureImprovements.md) Q65～Q69

## 1. 审计结论

`c359979` 对第二轮 Q59～Q64 均有实际改动：任务行增加领取 token 与条件更新，抽取类任务增加在途唯一约束，新建资料与首版本同事务，MCP 鉴权前移，AC-AI-05 的同步/异步判据已拆开。仓库记录显示默认与隔离数据库测试、迁移演练、前后端门禁通过；本轮没有独立重跑。

**仍发现 5 项需要处理的问题（Q65～Q69）。** 最关键的是，领取 token 只限制任务行，旧 worker 仍能提交 chunk、向量和版本状态；`index` 与 `reindex` 被允许同时运行，虽属于不同任务类型，却会修改同一版本及关联数据。新建资料的数据库孤儿问题已修，但竞争失败时 API 的结构化错误转换缺失。MCP 的匿名审计与数据库异常兜底也有边界缺口。

这些发现来自静态调用链与可达时序推导，没有生产事故证据。AI 分支仍不宜启用生产开关或作为发布候选；原计划中真实 Embedding、容量、内部 HTTPS、等效 pgvector 底座及 R11-S3 前置验收仍未完成。

## 2. 审计范围与方法

检查了 `36bb039..c359979` 的服务、路由、迁移、测试和文档；重点沿着 `claim_next → execute_claimed → process_extract/process_index → finish`、`extract → index → reindex`、上传并发去重和 `/mcp` 匿名/异常路径追踪状态变化。开始时工作区干净，HEAD 与远端分支一致。

本轮只做代码和文档静态复核，未运行测试、容器、迁移，也未连接数据库或外部模型。提交消息与进度台账中的测试数字属于此前施工记录，不作为本轮复验结果。Q65/Q66 应通过隔离 PostgreSQL 的双 worker 故障注入和并发交错测试验证修复。

## 3. 第二轮 Q59～Q64 复核

| 问题 | 判定 | 本轮证据边界 |
|---|---|---|
| Q59 失联任务租约 | 任务行写入已整改，业务写入未隔离 | `heartbeat`、进度和 `finish` 按 token 更新；抽取/索引服务仍直接提交业务数据，见 Q65 |
| Q60 同版本在途互斥 | 抽取类同组已整改，跨组仍可冲突 | `{extract,reindex}` 与 `{index}` 分组唯一；见 Q66 |
| Q61 原子建档 | 数据库事务已整改，HTTP 错误路径有遗漏 | document 与首版本同事务；竞争失败抛出的业务异常在新建 API 中未转换，见 Q67 |
| Q62 MCP 鉴权前移 | 指定路径已整改 | `/mcp` 对匿名通知与非法消息先认证；本轮未重跑端点测试 |
| Q63 畸形参数 | 指定路径已整改，异常兜底仍有边界 | `params` 形状与整数转换已校验；SQL 异常后的审计使用原会话，见 Q69 |
| Q64 无文本资料 AC | 文档已整改 | 需求将上传期 413/422 与 worker 的 `SOURCE_TEXT_NOT_FOUND` 分开 |

## 4. 新发现

### TA-AI-01（P1，Q65）：任务租约未约束抽取与索引的业务写入

[ai_jobs.py](../../backend/app/services/ai_jobs.py#L187) 的重新领取会替换 `claim_token`；[同文件](../../backend/app/services/ai_jobs.py#L399) 的 `finish()` 因 token 不匹配会丢弃旧 worker 的任务行结果。但 [process_extract()](../../backend/app/services/source_documents.py#L385) 直接提交版本状态与 chunk，[process_index()](../../backend/app/services/ai_indexing.py#L528) 直接提交版本状态与分批向量，都未检查本次领取的 token。新增 [租约测试](../../backend/tests/ai/test_ai_worker.py#L353) 使用无业务写入的 lambda handler，只证明任务行收尾被拒。

当旧 worker 在抽取或模型调用期间暂停超过 300 秒，新 worker 重新领取后，旧 worker 恢复仍可提交业务数据；最终 `finish()` 被拒不能撤销已经提交的 chunk、向量和版本状态。AC-AI-08 的“同一 job 只执行一次”尚缺业务层隔离。

**建议**：在每次业务写入前核验领取代号，并把代号条件与版本/chunk/向量更新置于同一事务；长批次逐批检查，一旦失租立即停止。若无法把外部模型计算锁入事务，应将任务语义明确为可重试、幂等，并给业务写入加版本代号。用真库让旧 worker 在失租后继续运行，断言它无法改写业务行。

### TA-AI-02（P1，Q66）：索引和重抽取被分组允许并发，却修改同一版本

[冲突组定义](../../backend/app/models/ai_job.py#L38) 将 `{extract,reindex}` 与 `{index}` 分开；[入队逻辑](../../backend/app/services/ai_jobs.py#L117) 只对同组在途任务互斥。抽取成功后在原任务仍 `running` 时排入 index 是正常交接，但管理员可在 index 已 `queued/running` 时再排 reindex；两个 worker 会并发执行。[process_extract()](../../backend/app/services/source_documents.py#L385) 改写 chunk 与版本状态，[process_index()](../../backend/app/services/ai_indexing.py#L528) 读取 chunk、写向量并改写同一版本状态。

结果可能是索引使用旧 chunk、重抽取删除或更新其关联数据，或两个任务先后把版本标成 `ready`/`failed`。现有用例验证同组入队复用及抽取到索引的交接，未验证 index 与 reindex 的双 worker 交错。

**建议**：将“可同时排队”和“可同时执行”分开：允许抽取任务完成后排索引，但在执行时对同一版本串行化，或把 index 入队移到 extract 终态提交之后；reindex 遇在途 index 时等待或返回明确冲突。补 index 正在处理时触发 reindex 的真库用例，核对最终 chunk、向量和版本状态一致。

### TA-AI-03（P2，Q67）：并发新建资料的业务错误没有在 API 转成结构化响应

[上传 API](../../backend/app/api/v1/source_documents.py#L232) 在创建前查哈希；第二段调用 `create_document_with_version()` 的 `try` 只捕获 `SourceStorageError`。[服务层](../../backend/app/services/source_documents.py#L225) 在竞争失败或此时查到已有归属时会抛 `UploadValidationError`。仓库未注册该异常的全局 FastAPI 处理器。真库并发用例直接调用服务函数，未经过 HTTP 路由。

因此两个新建请求并发上传相同文件时，数据库可保持“一个赢家、零孤儿”，但输家的接口可能返回未处理异常/HTTP 500，而不是约定的 `SOURCE_CONTENT_ALREADY_EXISTS` 422。管理员得不到归属信息，AC-AI-07 的错误契约未闭环。

**建议**：在第二段 `try` 同时捕获 `UploadValidationError` 并用 `upload_http_exception()` 转换；增加通过 HTTP 入口触发竞争的隔离真库用例，断言 422、归属上下文和零孤儿资料。

### TA-AI-04（P2，Q68）：匿名调用者仍可把任意 method 文本写入审计工具名

[/mcp 的拒绝路径](../../backend/app/api/mcp.py#L457) 调用 `_best_effort_method(raw)` 写审计；[该函数](../../backend/app/api/mcp.py#L430) 对未认证请求体的任意字符串 `method` 直接取前 50 字符返回，与函数注释“不能把未认证请求体里的任意字符串写进审计表”相反。`record_audit()` 会原样保存截断后的 `tool` 字段。

匿名请求可把自选文本塞入审计表，甚至放入原文/令牌片段，削弱 Q56 对拒绝审计的匿名化承诺。`token_prefix` 已固定匿名，但 `tool` 仍是另一条受控写入通道。

**建议**：未认证路径只记录固定占位或经白名单确认的协议方法名；未知字符串统一记 `(unparsed)`，不解析入库。增加自定义 method 包含敏感哨兵文本的测试，断言审计行不包含该文本。

### TA-AI-05（P2，Q69）：MCP 工具 SQL 异常后同会话审计可能再次失败

[工具兜底](../../backend/app/api/mcp.py#L343) 捕获任意异常并构造 `INTERNAL_ERROR`，随后在同一个 `db` 会话调用 [record_audit()](../../backend/app/services/ai_mcp_tokens.py#L137)。如果工具查询触发 PostgreSQL SQL 错误，当前事务进入 aborted 状态；未先 `rollback()` 的审计 INSERT/commit 也会失败。结果仍可能是 HTTP 500 且没有错误审计，与 Q63 状态记录“未审计 500 清零”不一致。

**建议**：兜底捕获后先回滚失败事务，再尝试写审计；若连接不可用，使用可用的独立审计会话或明确记录不可审计的运维日志，不承诺数据库不可用时仍能落库。补一个使 PostgreSQL 事务进入 aborted 状态的工具异常用例，验结构化结果和审计行。

## 5. 验收与处置建议

| 验收项 | 本轮意见 |
|---|---|
| AC-AI-07 | Q67 关闭前，并发新建资料只能判数据库零孤儿，不能判 HTTP 结构化拒绝 |
| AC-AI-08 | Q65/Q66 关闭前，任务行租约与同组入队通过，不等于业务写入不会交错 |
| AC-AI-15/19 | Q62 的匿名鉴权已前移；Q68 的匿名审计内容需收紧 |
| AC-AI-19 与错误可观测性 | Q69 关闭前，工具 SQL 错误的 `INTERNAL_ERROR`/审计仍缺真库证据 |
| AC-AI-09/14/20 | 真实模型、容量与 P4 仍是既有开放项，本轮没有新增运行证据 |

优先处理 Q65/Q66 的业务数据一致性，再补 Q67 的 API 错误转换和 Q68/Q69 的审计边界。整改后用隔离 PostgreSQL 故障注入与双 worker 交错复验；生产三个 AI 开关继续保持关闭。

## 6. 本轮交付

新增本报告，并把 Q65～Q69 登记到 [FutureImprovements.md](FutureImprovements.md)，同步更新 [AiFoundationProgress.md](AiFoundationProgress.md) 与 [AiMcpIntegration.md](AiMcpIntegration.md) 的当前进度和变更记录。本轮不修改代码、迁移或业务数据；自动化测试未重跑。
