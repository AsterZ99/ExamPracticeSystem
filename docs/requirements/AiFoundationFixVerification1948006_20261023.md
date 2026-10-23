# 1948006 整改独立复核（2026-10-23）

> **后续复核（2de2705，2026-10-23）**：Q142 配置/身份 P1 指定范围通过；新增 Q143 / P2（Bash 渲染失败码被吞）。最新结论与证据见 [复核报告](AiFoundationFixVerification2de2705_20261023.md)；下文为 1948006 历史记录。

## 1. 结论

已 fetch；本地与 `origin/feature/ai-foundation` 均为 `1948006bc621f87f4bf031e4729706d770d2901a`。审查开始时工作区干净，本轮以 `f220685` 为比较基线。

**Q141 按本轮服务链复核范围关闭；Q142 原四条拒绝路径通过，但配置解析仍有 P1 遗漏，暂不整体关闭。当前可继续独立预发布测试，仍不放行合入主线作为真实数据上线测试候选。**

剩余工作不只是重出离线包：须先收口 Q142 的实际 Compose 配置解析，再冻结候选和生成 Schema v2 真包，补终验、真实副本升级/恢复、核心浏览器链、容量、Q132 监控、灰度与签字。未合并、提交、推送或部署。

## 2. 指定整改复核

| 项目 | 本轮独立结果 |
|---|---|
| 多选乱序字母正文幂等 | **通过**：`options=[B,C,D,A]`，`[A,B]` 连续规范化保持 `[A,B]` |
| 普通/批量带引用改正答案 | **通过**：validate/暂存与正式答案均 `[A,B]`，学生 A+B 判对，正式引用各 1 |
| 普通/批量/编辑后无引用 no-op | **通过**：保持 `[A,B]`、零引用、学生判对 |
| 编辑后真实改成 `[D,A]`，无引用 | **拒绝**：`CITATION_REQUIRED_FOR_EVIDENCE`，原 `[A,B]` 和零引用不变 |
| 单选三审批路径回归 | **通过**：保持 A、零引用、学生正文 A 判对 |
| Q142 缺数据库镜像/错误 ID | **拒绝**：rc 1，均未到 `stop backend frontend` |
| Q142 普通 `.env` 镜像漂移/运行容器旧 ID | **拒绝**：rc 3，均未到停机 |
| 普通 `POSTGRES_IMAGE=...` 的 `.env` 出包 | **通过**：manifest 与真实 Compose 均取自 `.env` |
| 非普通格式及空进程变量 | **不通过**：见下节，仍属于 Q142 |

AI 审批诊断共 9 个独立真库场景（单选 3、多选 6），顺序复用既有保留 ID 夹具，均按新预期断言通过。本轮没有发现新的高置信度选择题缺陷；结论不扩展为所有输入或 UI 浏览器场景已验收。

## 3. Q142 剩余 P1：手写 `.env` 解析不等价于 Compose，仍可交付和运行不同镜像

**定位：** `scripts/export-images.sh:60`、`:62`；`scripts/release.sh:199`、`:200`；PowerShell 出包的 `^POSTGRES_IMAGE=` 过滤存在同类静态范围限制。

新脚本只抓取精确以 `POSTGRES_IMAGE=` 开头的行，并用 shell 的 `:-` 把空进程变量当成未设置。Compose 接受前导空白、等号两侧空白、`export` 前缀，且已设置为空的进程变量会覆盖 `.env`，随后由 Compose 的 `${POSTGRES_IMAGE:-...}` 选择缺省值。这两处语义不同。

### 3.1 已发生的独立复现结果

全部使用临时 `.env`，进程未设置 `POSTGRES_IMAGE`（最后一行除外）；custom 为 `registry.local/pgvector:custom`，缺省为 `epcs-postgres-pgvector:16-alpine-0.8.6`。

| 配置 | 真实仓库 Compose 渲染 | POSIX 出包/发布解析 | 动态结果 |
|---|---|---|---|
| `POSTGRES_IMAGE=custom` | custom | custom | 出包一致；与缺省 manifest 不同时，runner 在停机前拒绝 |
| `POSTGRES_IMAGE = custom` | custom | 缺省 | **出包 rc 0 却交付缺省；runner 对缺省 manifest rc 0 并继续开放 frontend 命令** |
| `  POSTGRES_IMAGE=custom` | custom | 缺省 | **runner 同样继续** |
| `export POSTGRES_IMAGE=custom` | custom | 缺省 | **出包 rc 0 却交付缺省；runner 同样继续** |
| `.env` 为普通 custom，进程 `POSTGRES_IMAGE=''` | 缺省 | custom | **出包 rc 0 却交付 custom，仍与 Compose 不同** |

带空格的第一组输入示例可直接复现：

```dotenv
POSTGRES_IMAGE = registry.local/pgvector:custom
```

runner 的新镜像 ID 和运行容器 ID 检查确实执行，但都检查了手写解析得到的缺省镜像；实际 Compose 使用 custom。若旧数据库容器当前仍用缺省镜像，它也能通过旧容器 ID 核验，后续 Compose 启动应用依赖时却可能切到 custom。离线目标机可能缺所需镜像，也不能保证实际运行内容受 manifest 约束。

**证据范围：**真实 `docker compose --env-file <临时文件> -f <仓库 compose> config --format json` 提供实际 db.image；真实 exporter/runner 在假 Docker/Git 的临时项目执行，日志证明选择与门控。假阶段返回成功，因此“继续开放 frontend”指命令序列，**不是已在错误镜像上真实上线成功**。没有对生产故障注入。PowerShell 未实跑，不能将 POSIX 的全部动态结果直接外推到 `.ps1`。

### 3.2 修复建议

1. 直接从**最终实际 Compose 渲染结果**读取 `services.db.image`，出包与发布共用同一判定；沿用真实的进程环境、`.env`、Compose 文件/覆盖配置。渲染失败必须拒绝。
2. 停机前对该镜像引用与 manifest、已加载 ID、运行容器真实 ID 逐一核对。保留本轮已通过的四条拒绝保护。
3. 补前导/等号空白、`export`、引号/注释、变量插值、空进程覆盖及 Compose override 的对照验证，断言“脚本取值 = 实际 Compose 值”；不能只断言脚本读到某个字符串。
4. 完成后再重出真包，在无预装镜像的独立环境禁 build/pull，仅凭包验证 vector、030→044、用户保留与恢复。

这是上轮 Q142 的未完成边界，本轮**沿用 Q142，不增加新问题编号**。

## 4. 独立门禁与验收映射

| 检查/命令 | 本轮结果 |
|---|---|
| `git fetch origin`、HEAD 对账 | 通过，本地/远端 feature 均 1948006 |
| 后端 `ruff check app tests ../scripts` | 通过 |
| 后端 `python -m compileall -q app tests` | 通过，rc 0 |
| 前端 `npm run type-check` | 通过，既有 node-linker 提示 |
| `bash -n` export-images / verify_release_package / release | 通过 |
| AI 真库启用后 `python -m pytest -q` | **905 passed / 23 skipped / 266 subtests，59.73s**；1 条既有 Pydantic 弃用提示 |
| `python -m pytest -q tests/test_release_runner.py` | **66 passed / 8 skipped / 54 subtests，6.04s** |
| `python -m alembic heads` | 唯一 **044 (head)** |
| 9 个独立审批诊断、Q142 原四拒绝 | 按新预期通过 |
| 配置对照与发布新增边界 | **Q142 剩余缺口复现** |

| 验收范围 | 判定 |
|---|---|
| AC-AI-24/30/31/32：Q141 指定候选/审批/判分 | 本轮服务链通过；浏览器和实际生产业务场景不在本次签收范围 |
| AC-R11-03 / S3-0：包身份、Compose 与数据库身份一致 | **Q142 尚未整体关闭** |
| AC-AI-01/02：兼容底座与全关迁移 | 上轮指定迁移证据保留；本轮未复做迁移/恢复，当前包未终验 |
| S3-1～5、Q132 | 当前候选的真实包、副本恢复、浏览器、容量、监控、灰度与签字仍待完成 |

全量与诊断顺序执行。真库仅使用独立审查项目 `epcs-ai-review-20261022`、回环 `55438/exam_system_ai_test`、专用卷，守卫在连接前断言，诊断只清理测试夹具保留 ID。生产及 Q131 旧隔离库 `55436` 未连接。审查结束已停止专用项目并删除其容器/网络，保留自身证据卷，未使用 `down -v`。

诊断脚本与 JSON 在 `/tmp/eps-review-1948006-lns5nyn2/`：`choice_fixed_review.py` / `choice-result.json`、`release_edge_review.py` / `release-edge-result.json`、`dotenv-probe-result.json`，各分支有独立日志。关键输入与输出已内嵌本文。

CI #50 全绿、默认 pytest 和 unittest 数字来自所有者，本轮未独立读取远端完整日志或重跑后两者。PowerShell、真实离线包、包级演练、目标机 vector/迁移/用户保留、浏览器、容量及生产副本恢复均未实跑。本轮没有构建/untag/load 生产应用镜像。

## 5. 文件与后续推进

仅新增本报告，同步 `docs/DEVELOPMENT.md`、`AiFoundationProgress.md`（§3.84 与 AC 状态）、`AiMcpIntegration.md`、`ExamPracticeSystem.md`、`FutureImprovements.md`、`R11S3AcceptancePlan.md`、上轮 `AiFoundationPreReleaseReview20261023.md`。Q141 已关闭的原登记移入本轮进度记录归档，Q142 补充剩余现象/诊断/建议。不修改业务、测试、迁移或部署配置。

推进顺序：**收口 Q142 实际配置解析 → 复核 → 冻结干净候选并重出 v2 真包 → 独立目标机终验 → 副本/核心浏览器/容量/监控/灰度/签字 → 再决定主线合并与真实数据切流。**文档检查通过：`git diff --check`、8 个文件新增报告入口、Q142 唯一性、Q141 移动归档和 §3.84 唯一性；新报告行尾空白检查通过。仅更新文档，未提交。
