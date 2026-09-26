# AI 基础建设第八轮审计报告：P4 整改复核

- 日期：2026-09-25
- 审计基线：`feature/ai-foundation@ad2bf66`，对比第七轮基线 `0cf9c1c`
- 范围：Q75～Q81 整改、迁移 `038`、P4 PostgreSQL 用例及 MCP 演练清理
- 方法：代码、测试源码、需求和施工归档静态复核；**未独立运行测试、迁移、演练或连接数据库**
- 问题台账：[FutureImprovements.md](FutureImprovements.md) Q82～Q87

## 1. 总体判定

本轮整改有实质进展：Q75 的 PostgreSQL `json` 分组错误、Q76 的排名后快照过滤、Q78 的并发唯一冲突与混合批次重放、Q79 的顶层白名单和服务端 `before` 快照，以及 Q80 的工程文档漂移，均有对应代码。归档的隔离 PostgreSQL 用例报告 6 passed，覆盖 P4 写链和双连接幂等；迁移演练 `DRILL PASSED`。这些结论限于已记录的场景，本轮没有独立复跑。

**P4 仍不宜判完整通过**：Q77 的新游标方案在响应丢失时无法重读当前页，Q81 的清理仍会误删同用户名令牌且遇到已有候选时被外键阻断；此外发现候选嵌套结构、累计统计和题目数量快照的边界问题。归档的 Ruff 命令实际报 3 个 F401，施工台账“全绿”与原始日志不符。AC-AI-21～28 保留已测路径成果，但本轮不做整体通过判定；AC-AI-36 的断点续传路径受 Q82 直接影响。生产 AI 开关继续关闭，主线 R11-S3 发布前置不变。

## 2. 本轮发现（按优先级）

### Q82（P1）：分页在交付响应前推进游标，丢包后无法恢复该页

[`get_audit_page`](../../backend/app/services/ai_audit.py#L459) 要求请求 cursor 精确等于服务端当前值，并在构造页后先提交新游标，再返回页内容（同文件 L491～525）。如果数据库提交成功、HTTP/JSON-RPC 响应却丢失，Agent 仅持有旧 cursor：重试会得 `INVALID_CURSOR`；`get_audit_status` 虽给出新 cursor，却不给丢失页的题目。随后从新 cursor 继续会永久跳过该页，而服务端的 `checked_count` 已把它算作已查。现有[单调游标用例](../../backend/tests/ai/test_ai_mcp_audit.py#L573)明确拒绝旧 cursor，只覆盖倒退/跳页，不覆盖“提交成功、响应丢失”。这与 §16.7 [AC-AI-36](AiMcpIntegration.md#L877) 的中断续传目标冲突。**静态高置信度，未注入丢包实测。**

**整改判据**：让同一请求键或上一页 cursor 可幂等重取完全相同的页，或分开“取页”和“确认已处理”步骤；服务端进度只能在可恢复的确认点推进。补提交成功但响应丢失、重试、status 续跑、finish 的真实 HTTP 故障注入。

### Q83（P1）：Ruff 归档失败，门禁“全绿”声明不成立

施工台账 [§3.31](AiFoundationProgress.md#L818) 将 `ruff check app tests ../scripts` 写为“全绿”；实际归档 `~/acceptance-archive/exam-system/2026-09-24-ai-seventh-fix/gate-ruff-compileall.log` 列出 3 个 F401：[`test_ai_mcp_audit_live.py`](../../backend/tests/ai/test_ai_mcp_audit_live.py#L26) 的 `NullPool`、`create_engine` 与同文件 L34 的 `require_ai_test_target` 均未使用，随后 compileall 才显示 `rc0`。同一日志没有 Ruff 成功退出记录。故不能用 compileall 的成功覆盖 Ruff 失败；本轮仍保留 pytest/迁移归档中确实报告的通过数。**这是原始日志与台账可直接对账的证据冲突。**

**整改判据**：删除未使用导入，在隔离环境重跑原 Ruff 命令并记录独立退出码；将台账中的这次 Ruff 结果更正为失败，追加修复后的新日志，避免覆盖原始证据。

### Q84（P2）：演练定向清理的属主边界和暂存外键链不完整

[`purge_script_owned`](../../scripts/mcp_agent_live_test.py#L75) 按固定用户名删除其**全部**令牌和相应审计事件，而非仅本次脚本创建的令牌；同名管理员签发给其他演练的令牌会被误删。题库按名称前缀 `LIKE` 删除，且先删题目（L117～129）；若该题已有 `AiProposalItem`，[`question_id` 外键为 `RESTRICT`](../../backend/app/models/ai_audit.py#L191)，清理会失败。即使没有候选，脚本已通过 `start_bank_audit` 创建 run，删除令牌和题库会使旧 run 的 owner/bank 置空并保留，不能称“脚本自有数据清完”。现有[清理用例](../../backend/tests/ai/test_mcp_agent_live_seed.py#L67)只预置了不同管理员的外部令牌、题库及绑定，没有同名管理员额外令牌和 P4 run/proposal。**外键阻断按代码和 DDL 静态推断，未在 PostgreSQL 独立复现。**

**整改判据**：使用本次运行专属标记或持久化创建 ID，仅清理确认由脚本产生的实体；按引用依赖先清理脚本 run/批次/候选/引用，再删除题目及题库；补同名管理员外部令牌不变、已有候选后重跑清理、旧 run 不残留的隔离 PostgreSQL 用例。Q81 的“全表删除”指定问题已消除，但完整数据隔离暂缓。

### Q85（P2）：`candidate.after` 只查容器顶层类型，嵌套值可绕过结构校验

[`_AFTER_FIELD_TYPES`](../../backend/app/services/ai_audit.py#L739) 只要求 `options` 是 dict、`tags` 是 list；[`rule_issues`](../../backend/app/services/ai_audit.py#L207) 不校验 tags 元素，并将选项值转为字符串检查。因而 `after={"tags":[1,"x"]}` 或 `after={"options":{"A":{"nested":"x"}}}` 可在题干/答案其余字段有效时拿到 `can_submit=true`、`can_batch_accept=true`，进入 pending。现有正式题目读取 schema 把标签建为 `list[str]`，而 [`base_question_hash`](../../backend/app/services/ai_audit.py#L87) 对 tags 做 `sorted()`，若 P5 直接接受混合数字/字符串标签会出现类型错误。P5 尚未实现，后果属于明确的前置风险，**不能声称当前正式题目已被写坏**。

**整改判据**：按题型验证 `options` 的键/值与 `tags: list[str]`，保证 validate 和 submit 共用同一校验；补嵌套对象选项、混合类型标签及合法值的用例，并在 P5 接受前再次校验。

### Q86（P2）：状态和收尾对一个 run 的全部候选做无界物化

[`_live_counts`](../../backend/app/services/ai_audit.py#L547) 每次 `status`/`finish` 都 `.all()` 取回该 run 的全部 `(kind, risk_flags)` 后在 Python 循环。代码注释称“由 `_MAX_BATCH_ITEMS` 与批次键共同约束”，但批次键没有数量上限；单批上限不能界定运行累计候选数。运行越久，状态接口内存与耗时越高；本轮 PostgreSQL 用例是少量候选，不能证明容量目标。Q75 的原 PostgreSQL SQL 错误已修复，本项是新发现的容量边界。

**整改判据**：用可在 PostgreSQL 上执行的聚合或持久计数，不把所有候选装入应用内存；在容量基线 AC-AI-14 中记录大量批次下 status/finish 的时延和内存。

### Q87（P2）：`snapshot_question_count` 实际是实时数量，删除或移库会改写进度

[`start_run`](../../backend/app/services/ai_audit.py#L402) 只冻结 `max_question_id`，没有保存题目 ID 集合或启动时数量；[`_snapshot_question_count`](../../backend/app/services/ai_audit.py#L529) 每次从当前 `questions` 重新 COUNT。若运行中删除或移出一题，`snapshot_question_count` 变小，`checked_count` 也随当前行变化；服务端可以在实际未读取那题的情况下判“完整”。这不影响“后来新增题目不会进旧 run”的上界机制，但影响进度与完整性说明。现有稀疏 ID 用例只验证静态数据，没有并发删除/移库。

**整改判据**：明确“运行开始时题目范围”的稳定语义并持久化总数或成员/处理状态；若允许题目消失，应单独计数并在收尾结果披露，而非静默缩小分母。补运行中删除/移库后的 status/finish 用例。

## 3. AC 与推进结论

| 范围 | 本轮判定 |
|---|---|
| Q75/Q76/Q78/Q79/Q80 | 指定缺陷有对应代码；归档 PostgreSQL 6 项与迁移演练可保留，但 Q79 的嵌套结构另列 Q85。 |
| Q77 / AC-AI-36 | 任意跳页与稀疏 ID 问题已处理；网络丢页后的恢复受 Q82 阻断。 |
| Q81 | 全表清理已去除；同名属主、外键和残留 run 受 Q84 影响，完整关闭暂缓。 |
| AC-AI-21～28 | 保留已测场景，不整体判通过；Q82、Q85、Q87 影响候选与准确汇总，Q83 影响门禁证据。 |
| AC-AI-14 / 29～37 / R11-S3 | 容量、管理员审核、真实 Agent 续跑及主线发布签收仍未完成；生产 AI 开关维持 `false`。 |

建议先修 Q82 和 Q83，再处理 Q84/Q85/Q87，最后把 Q86 放进容量取证。复验应包含响应丢失、已有 proposal 的脚本清理、嵌套 JSON、运行中题目变化和大量批次；每项都按实际日志与独立退出码更新台账。P5 审核在候选结构和快照进度语义收口后推进。

## 4. 审计交付与检查

- 改动文件：本报告、`FutureImprovements.md`、`AiFoundationProgress.md`、`AiMcpIntegration.md`；无业务代码改动。
- 检查：审阅 `0cf9c1c..ad2bf66`、相关测试源码与归档六份门禁日志；文档写入后核查本地链接和 `git diff --check`。未新增或运行测试、迁移、演练，未连接数据库。
- 限制：Q82/Q84/Q85/Q86/Q87 是静态控制流和数据模型推断；Q83 由现有原始日志直接证实。归档 `729 passed / 23 skipped` 与 6 项 P4 真库测试是施工方结果，本轮不冒称独立复验。
