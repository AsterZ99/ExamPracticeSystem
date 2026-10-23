# 主线准入整改独立复核（2026-10-22）

- 审查对象：`9651fe1`、`e180438`，相对上轮候选 `4cc3f23` 的改动。
- 已执行 `git fetch origin`；本地与 `origin/feature/ai-foundation` 均为 `e180438c788a374747ac9977cc4047e8b455aaa3`，`origin/main` 为 `f6b47cd`。审查开始时工作区干净。
- **结论：本轮整改有实效，但仍不放行合入 main 作为上线测试候选。新发现 Q139、Q140 两项 P1；继续在独立预发布环境整改。**
- 本报告更新上轮 [准入审查](AiFoundationMainlineReadinessReview20261022.md) 的当前判定；上轮的测量和问题原始记录保留。

> **后续复核（2026-10-23，f220685）**：单选三路径与 v2 三镜像出包指定整改通过；新 Q141 多选漂移、Q142 数据库身份未绑定实际 Compose/发布（P1）仍阻断上线测试准入。最新测量和结论见 [上线测试检核](AiFoundationPreReleaseReview20261023.md)，下文保留 e180438 历史证据。

## 1. 整改复核结果

| 项目 | 本轮独立结论 | 证据与边界 |
|---|---|---|
| Q135 生产兼容底座 | **Compose 接线与迁移指定路径通过** | 新建 Alpine/musl pgvector 容器：030 + 1 个夹具用户升级到 044，用户保留；空库升级到 044；两路均三个 AI 开关 false，vector 0.8.6。离线交付尚有 Q140 |
| Q136 正式选择题契约 | **上轮两个反例已修复，整体暂不签收** | list + 字母答案、dict 选项均写成正式文本数组与“北京”，学生判分 true，实际题目 ASGI GET 200；新增 Q139 证明规范化仍会改错答案 |
| Q137 CI 资源隔离 | **常规路径配置已整改** | job 使用唯一容器名、动态回环端口与自身名称清理；本轮未在实际 runner 注入跨 workflow 并发故障 |
| Q138 AI 真库车道 | **工作流配置已整改，本地完整车道复跑通过** | 精确测试库名、先迁移后启用变量；独立复跑 881 passed / 23 skipped / 255 subtests |
| Gitea CI #48 | **所有者报告全绿** | 本轮未直接读取该 run 的完整日志，不将其写为独立远端取证 |

## 2. Findings

### Q139 / P1：答案规范化不幂等，审批检查与实际写入不同，可无引用改错答案

**定位：** `backend/app/services/ai_audit.py:256`、`:315`；`backend/app/services/ai_review.py:366`、`:738`。

`_formal_answer()` 复用的字母解析优先把 A/B/C 识别成位置键，即使它已经是合法选项原文。`formal_choice_payload()` 先经 `formalize_after()` 转一次，再调用 `_formal_answer()` 转一次；审批 `_apply_to_question()` 又调用整个过程。合法的正式载荷因此会在不同阶段改变。

独立真库使用正式、可判分的题目：

```json
{"type":"single","content":"英文字母表的首字母是什么？","options":["B","C","A"],"answer":"A"}
```

原答案正文是 A（第三个选项），这是主系统允许的普通选择题。纯函数结果为：

```text
formal_choice_payload(q, {answer: "B"})       -> {answer: "A"}
formal_choice_payload(q, {answer: "A"})       -> {answer: "C"}
```

三条真实审批路径均复现：

| 路径 | 进入证据检查的载荷 | 审批结果 | 最终正式答案 | citation | 学生提交正文 A |
|---|---|---|---|---|---|
| validate → submit → accept | 无引用 format_fix；validate 回显/暂存 `answer=A` | accepted | **C** | 候选 0、正式 0 | **判错** |
| tags 候选 → accept_edited | 编辑载荷 `answer=A`，等于原答案 | accepted | **C** | 候选 0、正式 0 | **判错** |
| validate → submit → batch accept | 暂存 `answer=A` | accepted_count=1、failed_count=0 | **C** | 候选 0、正式 0 | **判错** |

审批侧先对尚未再次规范化的 `after` 执行 `_changed_evidence_fields()` 和引用检查，随后 `_apply_to_question()` 转换出另一份载荷并写库。前面的检查认为答案没有变化，实际却写了不同答案。因此它同时破坏预览/暂存/写入一致性和 Q115 的无引用证据变更防线；现有绿灯用例未覆盖选项正文与字母键重叠的场景。

**建议：**

1. 定义无歧义、幂等的正式形态；已是选项原文的答案不得再当位置键解释。字母输入在明确边界转换，歧义不能靠重复猜测消除。
2. 审批先计算最终规范化载荷，证据差异、引用主题、规则检查、实际写入使用同一份最终值；覆盖普通、编辑后、历史暂存和批量接受。
3. 补乱序字母正文、大小写/空白、多选文本数组的规范化稳定性与消费链回归；真正改答案且无引用必须拒绝并零写入。
4. dict 转 list 时保留原键到文本的映射；覆盖非 A 起始及不连续键，避免先丢键再按新下标解释答案。

本轮只记录和复现，没有修改业务代码或新增仓库测试。

### Q140 / P1：Compose 已换 pgvector，正式离线出包仍固定导出原版 PostgreSQL

**定位：** `docker-compose.yml:14`；`scripts/export-images.sh:169`、`:224`；`scripts/export-images.ps1:127`；`scripts/verify_release_manifest.py:46`。

当前 Compose 默认要求 `epcs-postgres-pgvector:16-alpine-0.8.6`，但 POSIX 与 PowerShell 出包入口均仍固定 `docker save postgres:16-alpine`。制品集合与 Schema v1 校验器只要求 `postgres-16-alpine.tar`，没有数据库镜像角色/身份与 Compose 的一致性验证。`build.sh` 只构建镜像并写构建清单，没有将该镜像纳入这套发布包。

**后果：** 即使接下来按当前脚本重出一份新提交的包，包里依然没有新 Compose 需要的数据库镜像。在没有预装该镜像的离线目标机上，加载全部交付 tar 仍无法满足依赖；复用已经运行的旧 PostgreSQL 容器则仍缺 vector，032 迁移失败。包级演练只 load 应用双镜像并执行 release-check `--help`，不启动交付数据库，不能证明这个依赖已交付。

这是**现有出包代码与新配置不一致**，不仅是“尚未生成新包”。本轮通过两平台出包入口、固定制品校验器与演练脚本静态对照确认，未执行真实出包或在生产机器故障注入。

**建议：**

1. 两平台出包按最终 Compose/显式发布配置导出实际数据库镜像，覆盖 `POSTGRES_IMAGE`，不再固定导出原版镜像。
2. 同步版本化 manifest、校验器、加载/发布步骤和文档，绑定数据库镜像引用、image ID、tar 摘要及扩展前置；保持未知/缺失制品拒绝规则。
3. 在独立、无预装目标镜像的验证环境，只靠包内制品、禁止 build/pull，启动数据库并验证 vector、全关迁移及用户数据保留；明确拒绝旧包或错误数据库镜像。

## 3. 本轮独立检查

所有写入仅发生在本轮专用数据库，未连接生产运行库或 Q131 旧隔离库 `55436`。

- AI 审查项目 `epcs-ai-review-20261022`：回环 `55438`，数据库 `exam_system_ai_test`，独立卷。
- Alpine 审查项目 `epcs-ai-review-native-20261022`：回环 `55440`，独立卷；数据库 `exam_system_ai_test` 和 `exam_system_review_upgrade`。030 的用户为本轮人工夹具，**不是本轮独立重做生产逻辑副本**。
- Alpine 镜像实测 ID：`sha256:4853d463fa1fd377527a8de82cb6c441142188e8b474be8da5efc55c2e91bb49`；Alpine 3.24.2、musl 1.2.6、PostgreSQL 16.15、vector 0.8.6。本轮复用本地既有镜像，未重建镜像。

| 命令/检查 | 本轮结果 |
|---|---|
| `git fetch origin` / HEAD 对账 | 通过，本地/远端 feature 均 e180438 |
| 后端 `.venv/bin/ruff check app tests ../scripts` | 通过 |
| 后端 `.venv/bin/python -m compileall -q app tests` | 通过，rc 0 |
| 前端 `npm run type-check` | 通过；npm 既有 node-linker 提示不影响退出码 |
| 后端 `AI_TEST_DATABASE_URL=...55438/exam_system_ai_test .venv/bin/python -m pytest -q` | **881 passed / 23 skipped / 255 subtests，67.31s**；1 条既有 Pydantic config 弃用提示 |
| 原 Q136 两条真实提交→审批→判分→ASGI GET | **均通过**；answer=北京、options=list、学生判分 true、GET 200 |
| Q139 新边界纯函数 + 三审批路径 | **缺陷全部复现**；暂存/编辑 A → 正式 C，零 citation |
| Alpine 030 + 1 用户 → head，AI 三开关 false | **通过，044 / vector 0.8.6 / 仍 1 用户** |
| Alpine 空库 → head，AI 三开关 false | **通过，044 / vector 0.8.6 / 0 用户** |
| 两平台离线出包依赖与新 Compose 对照 | **不一致，Q140**；静态确认，未运行真实出包 |

完整 pytest 与诊断脚本顺序执行，避免共享测试夹具并发清理。诊断脚本仅复用既有真库夹具的保留 ID，结束后清理自身夹具。测试 URL、SECRET_KEY、ADMIN_PASSWORD 均为隔离环境专用值。审查结束已停止上述两个专用项目并删除其容器/网络，保留自身证据卷；未使用 `down -v`。

本轮原始复现脚本与证据在 `/tmp/eps-review-20261022-eknrrebj/`：`choice_fixed_review.py` / `choice-fixed-result.json`、`choice_idempotence_review.py` / `choice-idempotence-result.json`、`native_migration_review.py` / `native-result.json` / `native-migration.log`。本报告已内嵌关键输入、输出和路径，临时目录不替代正式发布留证。

未重跑 unittest、默认无 AI 数据库车道、前端 Vitest/build、安装版浏览器或 Firefox/WebKit；未将上轮结果和所有者报告冒充本轮独立结果。没有重出发布包、合并 main、提交、推送或部署。

## 4. 验收映射与推进建议

| 验收范围 | 当前判定 | 下一步 |
|---|---|---|
| AC-AI-01/02：兼容底座迁移、AI 关闭 | 指定独立迁移路径通过；生产数据保全/恢复未签收 | 修 Q140，按最终包复核真实业务副本与恢复 |
| AC-AI-24/30/31/32：候选校验、接受、批量、正式题一致性 | **整体被 Q139 阻断**；原 Q136 反例通过 | 稳定规范化与最终载荷门控，补三审批路径/判分回归 |
| Q137/Q138：持续回归保护 | 配置整改、本地真库车道通过 | 保留并发资源归属及实际 CI 真库日志与 skip 基线 |
| 发布包完整性与 R11-S3 | **Q140 + 外部验收待完成** | 先修出包契约，再冻结候选、重出不可变包并补发布证据 |
| Q132 监控/告警 | 仍未落地 | 正式切流前落实可用性探测、通知与恢复演练 |

推进顺序：**先 Q139 → Q140 → 冻结候选和重出包 → 真实副本升级/恢复 → 登录/组卷/交卷核心浏览器链 → 容量、监控、灰度与签字**。CI 全绿是已有用例通过的证据，不能覆盖本轮新发现的审批语义和离线交付缺口。Firefox/WebKit 系统库问题保留为已知环境限制，不替代核心业务链验收。

## 5. 改动文件

本轮仅新增本报告并同步下列文档，无业务、测试或部署配置修改：

- `docs/DEVELOPMENT.md`：追加最新独立复核入口。
- `docs/requirements/AiFoundationProgress.md`：当前状态、§3.80、AC-AI-02/32。
- `docs/requirements/AiMcpIntegration.md`：当前进度与变更记录。
- `docs/requirements/ExamPracticeSystem.md`：当前进度与变更记录。
- `docs/requirements/FutureImprovements.md`：登记 Q139/Q140、补充 Q135/Q136 的独立复核边界。
- `docs/requirements/AiFoundationMainlineReadinessReview20261022.md`：链接本轮更新判定，保留原始审查历史。

文档检查：`git diff --check` 通过；新报告空白、七个文件新增报告入口的本地链接、Q139/Q140 与 §3.80 唯一性检查通过。既有 Markdown 行尾双空格不作无关清理。
