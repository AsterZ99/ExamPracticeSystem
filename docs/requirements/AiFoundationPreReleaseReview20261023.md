# 上线测试准入检核（2026-10-23）

> **后续复核（1948006，2026-10-23）**：Q141 指定服务链已关闭；Q142 原四拒绝路径通过，实际 Compose 配置解析仍有 P1 遗漏。当前判定与证据以 [整改独立复核](AiFoundationFixVerification1948006_20261023.md) 为准，下文保留 f220685 历史。

## 1. 判定与范围

审查 `f22068590b25a813b679d12e0dd0bf76730c5404`，相对 `e180438` 的整改；已 fetch，本地与 `origin/feature/ai-foundation` 一致，审查开始时工作区干净。

**暂不放行合入主线作为上线测试候选，也不放行使用真实题库/成绩切流。可以继续独立预发布环境的整改与验收测试。**

不是只剩真实离线包终验：本轮还独立发现两项 P1——Q141 多选答案规范化仍漂移、Q142 数据库镜像身份未贯穿实际 Compose 与发布入口。修复后再冻结候选、重出包并完成发布证据；主线冻结与生产 AI 开关约束维持。

| 本轮整改 | 检核结果 |
|---|---|
| Q139 单选乱序字母 | **指定路径通过**：普通、编辑后、批量接受均保留 A，零引用，学生正文 A 判对 |
| Q139 dict 原键映射 | 已有非连续键回归通过；不能据此宣称多选幂等，见 Q141 |
| Q140 Schema v2 与三镜像制品 | **指定脚本路径已落实**：必填数据库引用/ID、新数据库 tar、三镜像 load/核 ID；发布链已有用例全部通过 |
| 最终 Compose 与实际发布数据库 | **不通过，Q142**：`.env` 覆盖与出包解析分离，runner 不消费数据库身份 |
| 真实离线包与生产验收 | **未完成**，不以模拟脚本或 CI 全绿替代 |

## 2. Findings

### Q141 / P1：多选仍按字母键解释选项正文，审批重复转换可无引用改错答案

**定位：** `backend/app/services/ai_audit.py:303`、`:225`；`backend/app/services/ai_review.py:728`、`:366`。

原文优先只实现于 `_formal_answer()` 的 `single` 分支。`multiple` 仍调用 `_list_answer_option_keys()`；JSON 数组内的 `"A"` 等正文被优先当成位置键。`decide_proposal()` 虽提前规范化，`_apply_to_question()` 仍再次规范化，所以“只算一份载荷”没有贯穿写入。

合法正式选项 `options=["B","C","D","A"]`，多选答案原文 JSON 数组连续调用 `formal_choice_payload()` 的实测结果：

```text
["A", "B"] → ["B", "C"] → ["C", "D"] → ["D", "A"]
```

真 PostgreSQL 完整提交/审批/判分结果：

| 场景 | 输入 | validate/暂存 | 审批后正式答案 | 引用 | 学生提交正文 A、B |
|---|---|---|---|---|---|
| 普通接受 | 带同题相关原文，after.answer=`["A","B"]` | `["B","C"]` | **`["D","A"]`** | 候选/正式各 1 | **判错** |
| 批量接受 | 同上 | `["B","C"]` | **`["D","A"]`**，accepted=1 | 候选/正式各 1 | **判错** |
| 编辑后接受 | 原正确答案 `["A","B"]`；暂存无引用 tags 候选；编辑答案为 `["D","A"]` | 编辑载荷首先被转换成 `["A","B"]`，与原值相等，证据门控放行 | **`["B","C"]`**，accepted | **候选/正式均 0** | **判错** |

最后一行证明无引用证据变更限制仍可绕过；前两行同时证明预览/暂存与最终写入不一致。不是仅字面 JSON 格式不同，而是正确选项集合改变。

**建议：**

1. 对正式 JSON 文本数组逐项按选项原文解析，正文优先；字母输入兼容只在明确的非正式输入边界处理。复用主系统正式校验器优先识别已合法载荷，避免规则层宽松解析器重新解释正式答案。
2. 审批计算最终载荷后，证据差异、引用主题、规则和写入使用同一结果；写入阶段不得再转换成另一份答案。
3. 增加 multiple 乱序字母正文、dict 非连续键、合法正文中含逗号等场景的幂等与语义保持验证；普通/编辑后/批量均覆盖，验证真实判分与拒绝时零写入。

Q139 的单选反例可按指定范围签收；正式选择题整体不能签收。

### Q142 / P1：数据库镜像身份只绑定包，未绑定实际 Compose/发布，覆盖配置可交付或运行另一镜像

**定位：** `scripts/export-images.sh:55`、`scripts/export-images.ps1:86`；`scripts/release.sh:134`、`:188`；`scripts/release.ps1:173`。

**A. 出包与 Compose 使用不同配置源。** 两平台出包只读取进程环境的 `POSTGRES_IMAGE`，不解析 `.env`；Compose 正常读取 `.env`。本轮在临时项目中仅 `.env` 设置 `POSTGRES_IMAGE=registry.local:5000/epcs-postgres-pgvector:custom`、进程无覆盖：

| 实测对象 | 结果 |
|---|---|
| 真实 POSIX 出包脚本（假 Docker/Git 隔离） | rc 0，manifest/database tar 选择 `epcs-postgres-pgvector:16-alpine-0.8.6` |
| 真实仓库 Compose，使用该临时 `.env` 执行 `config --format json` | db.image=`registry.local:5000/epcs-postgres-pgvector:custom` |
| 两者是否一致 | **否；出包自检仍通过** |

因此按文档允许的 `.env` 覆盖方式，仍可能生成不含实际 Compose 所需数据库镜像的包；现有新增覆盖测试只设置进程变量，未覆盖这个入口。

**B. 发布入口未核验数据库身份。** Schema v2 校验器确实返回 `database_image/database_image_id`，包级演练也会核对它们；但 `release.sh` 与 `.ps1` 仍只读取、inspect 并约束 backend/frontend。数据库身份字段没有参与停机前的实际运行配置核验，注释要求 `POSTGRES_IMAGE` 一致不能替代执行检查。

本轮复用既有假 Docker 夹具，在临时目录执行真实 `release.sh --phase all`，分别注入数据库镜像不存在、数据库 ID 不同、`.env` 指向 stock PostgreSQL 三个分支。结果均为 **rc 0、零数据库镜像身份查询、继续到 database phase 和开放 frontend 的命令**。这属于编排门控的动态反例；数据库与服务阶段由 shim 返回成功，**不是三次真实上线成功，也未对生产注入故障**。PowerShell 的同类遗漏静态确认，未运行。

**建议：**

1. 出包从最终 Compose 渲染结果提取 db.image，或显式统一配置源并在不一致时拒绝；两平台覆盖进程变量、`.env`、缺省值三路。
2. runner 在停机/备份之前消费数据库引用/ID，核对最终 Compose 镜像与已加载 ID；已有数据库容器也要核对实际运行 image ID，不能只验证本地 tag。
3. 显式编排或验证数据库镜像升级前置，确认满足 pgvector 后再执行 032+；保持禁止现场 build/pull 和失败不开放流量。
4. 加入数据库缺失、同 tag 错 ID、`.env` 与 manifest 不同、运行容器仍为旧镜像的拒绝验证；包级终验继续验证真实 vector、全关迁移与数据保留。

Q140 的三镜像导出/load 接线可按指定范围确认；当前发布链整体仍不满足准入。

## 3. 独立检查与证据边界

| 检查 | 本轮独立结果 |
|---|---|
| `git fetch origin`、提交对账 | 通过，本地/远端 feature 为 f220685 |
| 后端 `ruff check app tests ../scripts` | 通过 |
| 后端 `python -m compileall -q app tests` | 通过，rc 0 |
| 前端 `npm run type-check` | 通过；既有 npm node-linker 提示 |
| `bash -n` export-images / verify_release_package / release 三脚本 | 通过 |
| AI 真库启用后 `python -m pytest -q` | **894 passed / 23 skipped / 266 subtests，58.92s**；1 条既有 Pydantic config 弃用提示 |
| `python -m pytest -q tests/test_release_runner.py` | **62 passed / 8 skipped / 54 subtests**；8 项为 Windows-only |
| `python -m alembic heads` | 唯一 **044 (head)** |
| 独立单选三审批路径 | 通过；正式 A 不变、零 citation、学生 A 判对 |
| 独立多选纯函数与三审批路径 | **Q141 全部复现**；引用门控及真实判分反例见 §2 |
| 独立 release 编排故障注入 + `.env` 出包/Compose 对照 | **Q142 复现**；未使用真实 Docker 写操作 |

AI 真库使用上轮创建的专用审查项目 `epcs-ai-review-20261022`，仅回环 `55438/exam_system_ai_test`、独立卷；先完整回归，再顺序执行诊断，避免夹具并发清理。连接前断言既有隔离守卫返回空拒绝理由，夹具结束只清理既有保留测试 ID。生产和 Q131 旧隔离库 `55436` 未连接。审查结束已停止专用项目、删除其容器/网络并保留自身证据卷，未使用 `down -v`。

独立诊断文件在 `/tmp/eps-review-20261023-z0WECJ5B/`：`choice_review.py` / `choice-result.json`、`release_binding_review.py` / `release-binding-result.json`，以及三个 runner 分支各自的 calls/日志。本文已内嵌关键输入、输出和边界，临时文件不替代正式发布留证。

Gitea #49 全绿为所有者提供的信息，本轮未独立读取其完整日志。没有重跑默认无 AI 数据库全量、unittest、真实离线包、Windows PowerShell、浏览器、容量或生产副本恢复；不将所有者报告和上轮结果写成本轮独立测量。本轮未构建/untag/load 生产应用镜像，没有提交、推送、合并或部署。

## 4. 验收映射与下一步

| 验收范围 | 判定 | 所需证据 |
|---|---|---|
| AC-AI-24/30/31/32：候选到正式题 | 单选指定整改通过；**整体被 Q141 阻断** | 多选正式文本幂等、三审批路径同值写入、引用与判分 |
| AC-AI-01/02：兼容底座与 AI 全关 | 上轮指定迁移证据保留；本轮发布身份仍被 Q142 阻断 | 最终包中数据库镜像=最终 Compose=实际运行 ID，vector 与副本迁移/恢复 |
| AC-R11-03 / S3-0：不可变包 | v2 制品/schema 的既有用例通过；**整体未完成** | 修 Q142 后冻结干净候选，真实三镜像包、无预装目标环境验收 |
| AC-R11-01～07：发布门控 | **数据库身份拒绝分支缺失，Q142** | 出包与两平台 runner 的正负路径、实际数据库镜像前置 |
| S3-1/2/3/4/5：发布候选验收 | 当前候选证据待完成 | 真实副本升级/恢复、核心浏览器链、容量、灰度/回滚、具名签字 |
| Q132 监控/告警 | 仍未完成 | 切流前具备可用性探测、通知和恢复记录 |

推进顺序：**Q141 → Q142 → 冻结并重出 Schema v2 包 → 无预装镜像独立环境验包与迁移 → 真实副本升级/恢复及核心浏览器链 → 容量、监控、灰度和签字**。独立预发布取证不替代 `R11S3AcceptancePlan.md` 规定的主线候选正式签收，也不自动批准合并或生产切流。

## 5. 本轮文档交付

本轮仅更新文档，无业务代码、仓库测试、迁移或部署配置改动：

- 新增本报告。
- `docs/DEVELOPMENT.md`：最新准入结论入口。
- `AiFoundationProgress.md`：当前状态、§3.82、AC-AI-02/32。
- `AiMcpIntegration.md`：当前进度、变更记录。
- `ExamPracticeSystem.md`：当前进度、变更记录。
- `FutureImprovements.md`：Q141/Q142 的现象、诊断、建议；Q139/Q140 的指定复核边界。
- `R11S3AcceptancePlan.md`：当前候选仍有工程阻断，终验不能提前签收。
- `AiFoundationMainlineFixReview20261022.md`：链接后续复核，保留历史输入与结果。

文档检查通过：`git diff --check`、新报告行尾空白、8 个文件新增报告入口的本地链接、Q141/Q142 与 §3.82 唯一性。未提交本轮文档。
