# AI 基础建设本轮施工评估与第六轮审视

- 日期：2026-09-24
- 对象：`feature/ai-foundation`，HEAD `d75b9e30d566a40ebfd5866889b8fefdbaec7d9c`
- 本轮施工：`cbdd533..d75b9e3`，新增双 worker 全链路演练
- 前次结论：[AiFoundationFifthAuditReport.md](AiFoundationFifthAuditReport.md)
- 问题台账：[FutureImprovements.md](FutureImprovements.md) Q72～Q74

## 1. 总体评价

本轮的方向正确，完成度较高：脚本在**隔离测试库**中启动真实 worker 进程、独立心跳线程和真实 embedding HTTP 客户端，以本地确定性桩替代模型，覆盖服务层建档/入队、抽取、自动排索引、向量落库、失联接管、失败隔离、长任务心跳和双 worker 分担。归档 [`fullchain-drill.log`](../../../../acceptance-archive/exam-system/2026-09-24-ai-fullchain-drill/fullchain-drill.log) 的 10 项判定均为 PASS；其中冻结任务是 `extract`，由 worker-b 接管，心跳在长索引期间从 14:17:50 前进到 14:18:20。这些证据比前五轮的单元/双连接静态组合更接近真实运行。

本次复核发现 **3 个演练驱动问题（Q72～Q74）**，其中 Q72 涉及测试隔离安全，必须先修。归档中的成功运行没有进入“冻结时正持任务行锁”的恢复分支；该分支的控制流目前无法按脚本说明正常收敛。因此 AC-AI-08 应表述为**实际走到的全链路路径通过，完整覆盖判定暂缓**。这不是认定 worker 业务实现有新缺陷，而是验收工具与证据边界需要收紧。生产三个 AI 开关继续保持 `false`。

## 2. 完成度与证据

| 目标 | 本轮证据与判定 |
|---|---|
| 健康资料全链路 | 资料 A/B 的版本 `ready`，chunk 与向量数分别为 8/8、4/4；脚本调用服务层建档/入队，worker 进程完成抽取和索引。**已覆盖**。 |
| 击杀/接管 | 归档显示 A 冻结在 `extract`，B 接管同一任务至 `succeeded`，chunk 数等于任务总数。**非持锁冻结路径已覆盖**。 |
| 失败隔离 | 无文本资料由 worker 以 `SOURCE_TEXT_NOT_FOUND` 失败，后续资料 B 仍 `ready`。**已覆盖**。 |
| 心跳 | 长索引跨越 30 秒间隔，心跳时间前进且 `locked_by` 未改变。**已覆盖桩服务延迟场景**。 |
| 双 worker 分担 | D/E 的 extract/index 四条任务均成功，由两个 worker 分担，版本向量全覆盖。**已覆盖**。 |
| 真实模型与发布 | embedding 是桩服务；真实 llama.cpp 维度、延迟分布、容量及内部 HTTPS 均没有本轮证据。**不得上调 AC-AI-09/14 或生产启用状态**。 |

审计只读检查了新脚本、`AiFoundationProgress.md`、`AiMcpIntegration.md`、`FutureImprovements.md`、归档日志与主线 R11-S3 计划；本轮未重新运行演练、测试、迁移或连接数据库。工作区在审计开始时干净，HEAD 与远端分支一致。

## 3. 发现的问题

### Q72（P0）：Python 演练入口未校验隔离数据库目标

[演练驱动](../../scripts/ai_fullchain_drill.py#L147) 直接使用环境中的 `DATABASE_URL` 创建 engine；[main()](../../scripts/ai_fullchain_drill.py#L555) 只检查变量非空。脚本文档还给出直接运行 Python 的命令。已有的 [隔离守卫](../../backend/tests/ai/guard.py#L65) 要求回环地址与精确测试库名，但此入口没有调用它。随后脚本会创建 profile/资料/任务、启动真实 worker，并以 [全表 UPDATE](../../scripts/ai_fullchain_drill.py#L61) 改写所有 `running` 任务心跳。

经 [shell wrapper](../../scripts/ai_fullchain_drill.sh#L11) 运行时会从受控测试库脚本取得 URL；归档成功运行没有生产连接证据。风险在于**直接入口**或未来复用时误传生产 URL：代码会在首次连接前不做身份校验，并对目标库进行多类写入。这与 AC-AI-03 的测试隔离要求相冲突。

**建议**：在 Python 入口创建 engine **之前**强制调用共享的 `check_database_target()`/`require_ai_test_target()`，校验实际 `DATABASE_URL`；同时校验临时 storage root。负向用例应断言生产库名、局域网主机、缺失 URL 均在任何连接和 worker 启动前被拒绝。将 `force_stale` 限定到本轮冻结的 job ID，避免全表改写。

### Q73（P1）：持行锁冻结分支的恢复逻辑不可达

[阶段 1](../../scripts/ai_fullchain_drill.py#L367) 冻结 A 后，先调用 `force_stale()`。该函数执行 `UPDATE ai_jobs ... WHERE status='running'`；若 A 正持有目标任务行锁，更新会等待冻结进程释放锁，而 A 不会主动释放。即使更新返回，脚本又在 [检查并击杀冻结进程之前](../../scripts/ai_fullchain_drill.py#L372) 调用 `wait_all_terminal(300)`；持锁任务一直是 `running` 时，该等待必超时，后面的 SIGKILL/二次回收分支走不到。

成功归档里只有 `已 SIGSTOP ... type=extract` 和 worker-b 直接接管，没有“冻结任务仍 running → SIGKILL a 后二次回收”记录。故“冻结点持锁与不持锁两分支都收敛”的施工声明超出已有证据。该缺口影响演练的确定性和 AC-AI-08 完整覆盖表述，不直接证明任务业务代码错误。

**建议**：按冻结的 job ID 做有超时的目标操作；持锁路径先识别锁不可取或在短期限后击杀 A，释放锁再拨过期，随后等待终态。把“持锁冻结”和“非持锁冻结”做成可重复触发的两条独立演练，分别归档 PASS，而不是依赖 SIGSTOP 时机随机命中。

### Q74（P2）：判定失败时仍删除 worker 现场日志

[run()](../../scripts/ai_fullchain_drill.py#L525) 的 `self.check()` 只记录 `False`，并不抛异常；三个阶段返回后，脚本先在第 542 行删除 `self.tmp`，第 544 行才汇总失败项。因此任一 J1～J5 判定为 FAIL 但没有异常时，worker 日志与临时文件被删掉，随后才输出 `DRILL FAILED`，与注释“失败保留现场”不一致。

**建议**：先汇总全部判定，再仅在全部通过时清理临时目录；失败时输出日志位置，并将 worker 日志纳入归档。补一个 `check(False)` 的纯本地负向用例。

## 4. 项目仍有哪些前置

1. **本轮脚本可信度**：先修 Q72，再修 Q73/Q74，并在隔离测试库分别重跑持锁与非持锁接管；补齐负向隔离和失败留痕证据后，再将 AC-AI-08 恢复为无保留的完整判定。
2. **主线发布 R11-S3**：在 `main` 使用最终不可变包完成线上 014 备份副本升级/恢复、真实浏览器核心链、混合容量、灰度回滚与具名签字。现有 [R11-S3 计划](R11S3AcceptancePlan.md) 记录 S3-1/2/3/5 尚缺证据；AI 分支不得替代该发布线验收。AI 合并会推进 Alembic head，须在主线验收完成后重新导出发布包。
3. **AI P0/P2/P3 启用前置**：AC-AI-01 后半句需真实业务副本证明题目/成绩不变；AC-AI-09 需真实 llama.cpp 地址与实测维度；AC-AI-14 需 10,000 资料/≥100,000 chunks 的代表性数据和 P95；内部 HTTPS 与等效 pgvector 镜像接线仍未完成。
4. **后续产品阶段**：P4 的审计运行/候选提交、P5 的管理员审核与正式引用尚未施工；AC-AI-20 的完整注入与审核绕过判定也在后续阶段。保持“先候选、后人工审核”的边界。

## 5. 推荐推进顺序

| 顺序 | 具体动作 | 结束判据 |
|---|---|---|
| 1 | 修演练安全入口和故障分支（Q72～Q74） | 错目标零连接；两类冻结分支各有可复核 PASS；FAIL 保留 worker 日志 |
| 2 | 主线 R11-S3 外部验收 | 014 副本、浏览器、容量与签字证据齐备，复核 S3-4 既有灰度/回滚证据对最终包是否适用；按既定冻结规则施工 |
| 3 | 拿真实 Embedding 输入并做隔离库/副本实测 | AC-AI-09 的维度探针、异常与检索结果通过；AC-AI-14 容量报告达到判据 |
| 4 | 在发布窗口处理 AI 合并与底座接线 | R11-S3 已签收，等效 pgvector 镜像先于迁移，重新导出并验不可变包；HTTPS 与备份回滚方案齐备 |
| 5 | 按 P4 → P5 → P6 开发并验收 | 候选提交不直写正式题库，管理员审核闭环，真实 Agent/安全/容量/恢复验收完成后才启用开关 |

## 6. 本轮交付与检查

- 改动文件：`AiFoundationRoundAssessment.md`（本报告）、`FutureImprovements.md`（Q72～Q74）、`AiFoundationProgress.md`（§3.25、AC 映射与下一步）、`AiMcpIntegration.md`（当前进度与变更记录）。未修改业务代码或演练脚本。
- 检查：`git diff --check` 通过；四份改动文档的相对本地链接检查通过（无缺失）；核对 `d75b9e3` 的脚本控制流、归档 `fullchain-drill.log` 与 R11-S3 计划。未运行自动化测试、迁移或演练，也未连接数据库。
- 验收映射：AC-AI-03 的原有隔离证据保留，新入口 Q72 待修；AC-AI-08 的已测任务链通过，持锁冻结分支 Q73 待补；AC-AI-09/14 与 R11-S3 仍按原计划等待真实输入和发布证据。Q74 影响失败现场取证。
- 风险与后续：先收口 Q72 的目标隔离，再修 Q73/Q74 并重跑对应隔离库演练；生产 AI 开关维持 `false`。
