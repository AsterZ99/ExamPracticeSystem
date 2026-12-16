# AI 基础建设第二轮审计报告

审计日期：2026-09-24  
审计分支：`feature/ai-foundation`  
审计基线：`ab8bddb`（第一次报告）→ `36bb0396ff51a0f4612961e384d06be6d5087110`（本轮整改提交）  
关联文档：[第一次审计报告](AiFoundationAuditReport.md) · [施工进度](AiFoundationProgress.md) · [问题台账](FutureImprovements.md)

## 1. 结论

`36bb039` 对第一次审计的 Q51～Q58 均做了有针对性的修改。原件卷、worker 入口、后台抽取、MCP 读取范围、匿名审计、profile 覆盖核验与版本号行锁在代码中可见。提交和施工台账记录了测试、迁移及 Compose 检查通过；本轮没有独立复跑这些检查。

**第二轮静态审计发现 6 项待处理问题（Q59～Q64）。** 其中 Q59～Q61 涉及任务并发和资料归属，Q62～Q63 涉及 MCP 的鉴权与错误处理，Q64 是验收口径与实际异步行为不一致。因而“Q51～Q58 的典型场景已整改”有代码依据，但“资料处理并发与 MCP 边界已完整闭环”尚不能成立。建议在进入启用验收前先处理 Q59～Q63，并明确 Q64 的验收判据。

当前分支未合并到 `main`，三个 AI 开关在 Compose 中仍默认为 `false`。本报告没有发现这些路径已进入现有生产流量的证据；生产启用仍需满足原计划的真实 Embedding、容量、HTTPS、等效 pgvector 底座和 R11-S3 前置条件。

## 2. 方法与证据边界

本轮逐文件审阅 `36bb039` 相对 `ab8bddb` 的代码、迁移、Compose、脚本、测试与文档，并追踪任务领取→执行→收尾、上传→版本登记以及 `/mcp` 请求分类→鉴权→工具调用的调用链。只读检查了 Git 状态和历史；开始审计时工作树干净，本地分支比 `origin/feature/ai-foundation` 超前 1 个提交。

本轮未启动容器、连接数据库或 Embedding 服务，也未运行自动化测试。下文“已整改”指静态实现与既有用例/提交记录相符，不等于本轮运行复验。并发问题是根据可达执行顺序推导，应通过定向真库测试完成复现和修复验收。

## 3. 上轮 Q51～Q58 复核

| 上轮问题 | 本轮判定 | 依据与限制 |
|---|---|---|
| Q51 原件持久化 | 代码侧已整改 | `docker-compose.yml` 中 backend/worker 挂同一 `source_documents` 卷，`scripts/ai_compose_assert.sh` 检查渲染配置；本轮未重跑 Compose |
| Q52 worker 与索引衔接 | 典型路径已整改，仍有并发缺口 | 新增 `app.ai_worker`、索引排队和心跳；Q59、Q60 指出领取归属与同版本任务去重仍不足 |
| Q53 HTTP 重复抽取 | 代码侧已整改 | 上传及 process/reindex 只做结构探针，全文抽取在 worker；无文本结果落任务/版本 |
| Q54 跨资料去重 | 顺序场景已整改，竞争场景未闭环 | 创建资料前查重；Q61 指出先查后写存在跨请求竞态 |
| Q55 停用后直读 chunk | 代码侧已整改 | 读取复用 `bank_source_state()` 的 active/ready 范围 |
| Q56 令牌审计 | 已整改指定拒答路径，协议边缘仍有缺口 | 拒绝鉴权使用固定匿名标识；Q62、Q63 指出早退和畸形参数路径 |
| Q57 profile 完整性 | 代码侧已整改 | 激活前逐 chunk 检查向量及 text hash，检索范围按版本核对覆盖 |
| Q58 同资料版本号竞争 | 代码侧已整改 | PostgreSQL 取号前锁 document 行，唯一冲突转结构化错误；本轮未复跑真库竞态用例 |

## 4. 新发现

### RA-AI-01（P1，Q59）：失联任务回收缺少执行归属校验

**证据**：[ai_jobs.py](../../backend/app/services/ai_jobs.py#L102) 在心跳超过 300 秒后可重新领取 `running` 任务并覆盖 `locked_by`；[同文件](../../backend/app/services/ai_jobs.py#L172) 的心跳线程只检查 `status == running`，没有核对领取者；[finish()](../../backend/app/services/ai_jobs.py#L216) 也不核对领取者或本次领取代号。

**影响**：原 worker 若因短暂数据库故障或进程暂停失去心跳，第二个 worker 领取后，原 worker 恢复仍可能继续续租、写业务结果和收尾。同一任务可能并行执行，后收尾者覆盖先收尾者的状态。30 秒心跳降低发生概率，但不提供失联后的归属保证。

**建议**：每次领取分配递增 lease/generation 或不可复用的 claim token；心跳、进度与完成都用该 token 条件更新。旧领取者更新 0 行时停止写入；业务处理应设计成幂等，并以真库双 worker 故障注入验收。

### RA-AI-02（P1，Q60）：同一版本可同时排入多个抽取任务

**证据**：[source_documents.py API](../../backend/app/api/v1/source_documents.py#L329) 的 `_preflight_and_queue()` 每次调用都直接 `enqueue()`；[ai_jobs.py](../../backend/app/models/ai_job.py#L74) 无“同一目标仅一条在途处理任务”的约束。新增的 [worker 用例](../../backend/tests/ai/test_ai_worker.py#L259) 甚至允许上传自动抽取与手动 reindex 两条任务并存，只用单 worker 顺序执行验证。

**影响**：两名管理员连续点击 process/reindex，或上传后立即点击 reindex，两个 worker 可同时操作同一版本。`process_extract()` 分别写 `extracting`、chunk 和 `ready`；同一 ordinal 的插入会竞争唯一约束，任务结果与版本状态也可能互相覆盖。Q59 的失联回收还会放大这种并发。

**建议**：在入队事务内对目标版本加锁，复用已有在途 extract/reindex/index 任务或返回明确冲突；必要时加数据库部分唯一索引。补双 worker 同版本请求的真库验收，覆盖 chunk 唯一约束及最终版本状态。

### RA-AI-03（P1，Q61）：资料新建与版本登记分开提交，失败会留下空资料

**证据**：[上传 API](../../backend/app/api/v1/source_documents.py#L229) 先调用 `assert_content_unowned()`，再调用会立即提交的 [create_document()](../../backend/app/services/source_documents.py#L160)，之后才在 [add_document_version()](../../backend/app/services/source_documents.py#L174) 插入唯一 `storage_key`。两次新建请求可同时在查重时看到“未归属”；后提交版本的一方会被唯一约束拒绝，而它的 document 已提交。即使没有竞争，后续原件持久化失败也会发生在 document 提交之后。Q58 的行锁按各自 document ID 加锁，不能序列化这两个请求。

**影响**：错误响应可以是结构化的，但失败请求可能留下 `current_version_id = NULL` 的资料，正是 Q54 曾要消除的残留。现有真库用例覆盖先后上传到两份已有资料，未覆盖两个新建请求的竞态或存储失败后的回滚。

**建议**：让 document 创建与版本登记处于同一事务，遇唯一冲突整体回滚；或先在全局内容归属记录上取得可序列化的锁，再创建 document。补两个新建请求使用相同文件的并发验收，断言最终只有一个资料和一个版本。

### RA-AI-04（P2，Q62）：MCP 部分请求在 Bearer 校验前返回

**证据**：[/mcp 端点](../../backend/app/api/mcp.py#L376) 对 JSON 解析错误、通知和非法请求分别返回 400/202/400，Bearer 解析与 `_handle_request()` 鉴权在其后。`notifications/initialized` 无令牌也会得到 202。模块头部约定“功能闸门→Bearer 校验→协议处理”，需求 AC-AI-15 要求无令牌访问 MCP 被拒绝。

**影响**：这些请求没有经过令牌校验，也没有拒绝审计；虽然当前不返回资料正文，但协议边界与验收口径不一致，无法用“所有 MCP 请求都受令牌约束”来描述实际行为。

**建议**：功能闸门之后先认证，再分类并处理协议消息；若协议规定通知返回 202，也只对通过认证的通知返回。把无令牌通知、非法 JSON、非法 JSON-RPC 请求纳入端点测试和审计判据。

### RA-AI-05（P2，Q63）：MCP 畸形参数可触发未审计的 500

**证据**：[mcp.py](../../backend/app/api/mcp.py#L265) 用 `params = body.get("params") or {}` 后直接 `params.get(...)`；非空数组或字符串作为 `params` 时会抛 `AttributeError`。`_call_tool()` 只捕获 `ToolInputError`；[ai_mcp_tools.py](../../backend/app/services/ai_mcp_tools.py#L145) 的 `int(bank_id)` 对缺失/非数字值会抛 `TypeError`/`ValueError`。这些异常在正常审计写入前发生。

**影响**：已认证调用者可用格式错误的 JSON-RPC 入参得到 HTTP 500，且该次调用可能没有 `mcp_audit_events` 记录。当前新增用例只覆盖 `arguments` 为非空字符串，未覆盖 `params` 类型和 `bank_id` 转换失败。

**建议**：在分发前验证 `params`、`name`、`arguments` 的类型和必需字段；工具层把整数转换错误统一翻译成 `ToolInputError`。畸形请求返回 JSON-RPC `-32602`，并按拒绝/错误状态留审计。

### RA-AI-06（P2，Q64）：无文本资料验收标准仍写成同步 413/422

**证据**：[需求 AC-AI-05](AiMcpIntegration.md#L824) 把“无文本资料返回结构化 413/422”与上传拒绝并列；[施工进度 AC 映射](AiFoundationProgress.md#L576) 仍称五类负路径均断言 HTTP 413/422 且不落行。当前 [API 文档串](../../backend/app/api/v1/source_documents.py#L7) 和 [worker 用例](../../backend/tests/ai/test_ai_worker.py#L240) 明确采用“上传成功创建版本与任务，worker 后续将无文本资料标记为失败”。

**影响**：同一 AC 的验收标准与实现路径不一致，验收人员可能按同步 422 判失败，或按异步失败判通过却无法解释旧文字。此项是文档与判据缺陷，尚不能给 AC-AI-05 一个无歧义的通过结论。

**建议**：将 AC-AI-05 拆为上传期结构错误返回 413/422、处理期无文本返回带码失败状态两条；更新进度表对应证据，并分别验 HTTP 响应与任务/版本最终状态。

## 5. 验收映射与整改顺序

| 验收项 | 第二轮意见 |
|---|---|
| AC-AI-05 | Q64 修订验收口径后复核；无文本资料以任务/版本状态验收 |
| AC-AI-07 | Q61 关闭前，只能确认顺序去重和同资料版本号竞态；新建资料并发归属未闭环 |
| AC-AI-08 | Q59、Q60 关闭前，不能宣称同一任务及同一版本在多 worker 下不会重叠执行 |
| AC-AI-15/19 | Q62、Q63 关闭前，不能宣称全部 MCP 请求先鉴权且拒答完整留审计 |
| AC-AI-09/14/20 | 仍缺真实模型探针、容量基线或 P4 实现；本轮没有增加运行证据 |

建议先修 Q59～Q61 的事务与并发约束，再修 Q62～Q63 的协议入口，最后统一 Q64 的 AC 文字和验收用例。修复后用隔离 PostgreSQL 双 worker 故障注入、并发上传、MCP 畸形请求及实际部署链路复验。生产开关继续按现有要求保持关闭。

## 6. 本轮交付与检查

| 项目 | 本轮结果 |
|---|---|
| 新增 | 本报告；在 `FutureImprovements.md` 登记 Q59～Q64 |
| 同步 | `AiFoundationProgress.md`、`AiMcpIntegration.md` 的当前进度/变更记录 |
| 代码与数据库 | 本轮未修改代码、迁移或业务数据 |
| 自动化测试 | 本轮未运行；`36bb039` 的历史测试结果仅作为提交记录 |
| 格式检查 | 文档补丁执行 `git diff --check` |
