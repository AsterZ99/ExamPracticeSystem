# 2de2705 整改独立复核（2026-10-23）

## 1. 结论

已 fetch，本地与远端 feature 提交一致，审查候选 `2de2705` 相对 `1948006` 的整改；审查开始时工作区干净。

**Q142 的配置解析与数据库身份绑定 P1 按本轮范围关闭。** 八类真实 Compose 配置对照通过，原有身份拒绝保护的仓库回归通过。新增 **Q143 / P2**：Bash 发布入口在渲染输出仍可解析时吞掉渲染命令失败码，应在冻结正式候选前修复。

可以继续独立预发布、准备发布候选；**真实数据上线测试与生产切流仍未放行**。真实离线包尚未重出，目标机 vector/迁移/数据保留与恢复、浏览器、容量、Q132 监控、灰度和签字仍待完成。没有将 CI 全绿等同包级终验，也未批准主线合并。

## 2. Q142 独立对照结果

在临时项目中执行真实 exporter/runner；只有 `docker compose config --format json` 委托本机真实 Docker Compose，使用仓库 Compose 文件的副本和临时 `.env`。其余 Docker/Git 操作由既有夹具隔离，不构建、不保存真实镜像、不操作业务容器。临时 override 文件参与真实渲染。

| 配置 | exporter 选择的镜像 | runner 与匹配 manifest 对账 |
|---|---|---|
| 普通 `POSTGRES_IMAGE=custom` | custom | 通过 |
| 等号两侧空白 | custom | 通过 |
| 前导空白 | custom | 通过 |
| `export` 前缀 | custom | 通过 |
| 引号与行尾注释 | custom | 通过 |
| `.env` 变量插值 | custom | 通过 |
| `.env` custom + 空进程覆盖 | 缺省 pgvector 镜像 | 通过 |
| Compose override 文件 | override 指定的 custom | 通过 |

custom 实测为 `registry.local/pgvector:custom`；缺省为 `epcs-postgres-pgvector:16-alpine-0.8.6`。**16 个脚本场景均 rc 0，出包 manifest 与实际渲染一致**。实际 Compose 渲染 custom 而 manifest 为缺省时，runner **rc 3、未到停机**。

真实渲染失败且无 stdout、JSON 损坏、缺少 db.image 三类场景，两脚本均在保存/停机之前拒绝。发布测试中数据库缺失、ID 不符、配置漂移、运行容器旧 ID 的既有拒绝断言继续通过。

PowerShell 改动已静态检查：同样调用 Compose 并检查 `$LASTEXITCODE`、解析失败/空镜像拒绝，保留数据库身份检查；本轮没有 PowerShell 运行环境，不能将上述 POSIX 动态结果外推为 Windows 实跑。

## 3. Q143 / P2：Bash 发布入口会忽略“有可解析输出的渲染失败”

**定位：** `scripts/release.sh:200`（重点为管道末尾 `|| true`）。

当前将 `docker compose config` 与 Python 解析放入同一管道，在管道失败后 `|| true`，随后只检查 `TARGET_DATABASE_IMAGE` 是否非空。如果 Compose 已输出可解析配置再以非零退出，Python 仍输出 image；管道失败被吞，非空检查也会通过。

隔离故障注入在真实 Compose 输出 JSON 后强制 `exit 17`；其余镜像身份、运行 ID 与 manifest 匹配，数据库/服务阶段由夹具返回成功：

| 入口 | 注入结果 | 脚本结果 |
|---|---|---|
| `export-images.sh` | 完整 JSON + 渲染 rc 17 | **rc 1，未保存**；显式检查渲染命令状态有效 |
| `release.sh --phase all` | 相同 JSON + 渲染 rc 17 | **rc 0，进入停机与开放 frontend 的命令序列** |

这是确定性的失败状态处理缺陷；**本轮没有观测到真实 Compose 自然产生该组合，也没有实际上线故障**。不将它提升为新的 P1，也不把它解释为 Q142 配置取值修复失效。它与“渲染失败即拒绝”的发布门禁约定不符，应在冻结正式发布候选前补齐。

**建议：**先独立捕获 Compose 原始 JSON 并显式检查退出码，失败立即退出；成功后单独解析并检查 db.image。可沿用 exporter 已有结构。增加“非零退出 + 完整 JSON”的拒绝用例，断言未停机/备份、未执行数据库阶段；保留空输出/损坏 JSON/缺字段拒绝。

## 4. 独立门禁、AC 映射与边界

| 检查/命令 | 本轮结果 |
|---|---|
| `git fetch origin`、提交对账 | 通过，均 2de2705 |
| `ruff check app tests ../scripts` | 通过 |
| `python -m compileall -q app tests` | 通过，rc 0 |
| `npm run type-check` | 通过，既有 node-linker 提示 |
| `bash -n` 三个发布/出包脚本 | 通过 |
| AI 真库启用后 `python -m pytest -q` | **909 passed / 23 skipped / 266 subtests，61.29s**；1 条既有 Pydantic 弃用提示 |
| `python -m pytest -q tests/test_release_runner.py` | **70 passed / 8 skipped / 54 subtests**；8 项为 Windows-only |
| `python -m alembic heads` | 唯一 **044 (head)** |
| 真实 Compose 配置矩阵 + 真实两脚本（其余 Docker 操作隔离） | 16 个正向场景通过；渲染/manifest 不同在停机前拒绝 |
| 渲染错误分支 | 空失败/坏 JSON/缺 image 均拒绝；有完整 JSON 的非零退出复现 Q143 |

| 验收范围 | 当前判定 |
|---|---|
| Q142 / AC-R11-03：最终 db.image 与交付/发布一致 | 本轮配置矩阵与身份保护通过，Q142 归档 |
| 发布渲染失败必须拒绝 | Q143 / P2 待修 |
| Q141 / AC-AI-24/30/31/32 | 既有指定关闭结果保留；本轮业务代码无变化，全量回归通过，不冒充再次完成独立浏览器验收 |
| S3-0：当前候选不可变包 | 尚未重出；测试夹具不是真包 |
| S3-1～5 / Q132 | 当前候选的真实副本/恢复、核心浏览器、容量、监控、灰度、签字仍待完成 |

全量真库使用独立审查项目 `epcs-ai-review-20261022`、回环 `55438/exam_system_ai_test`、专用卷。未连接生产或 Q131 旧隔离库 `55436`。本轮没有执行真实出包、包级演练、镜像 build/untag/load、生产迁移或部署。审查结束已停止专用项目并删除其容器/网络，保留自身证据卷，未使用 `down -v`。

诊断脚本与结果在 `/tmp/eps-review-2de2705-wHNPduTl/compose_render_review.py`、`compose-render-result.json`，各分支保留 `script.log`；关键配置与结果已内嵌本报告。Gitea #51 全绿及默认 pytest/unittest 数字来自所有者，本轮未独立读取远端日志或重跑后两者。

## 5. 文档交付与推进

仅新增本报告并同步 `docs/DEVELOPMENT.md`、`AiFoundationProgress.md`（§3.85、Q142 原记录归档）、`AiMcpIntegration.md`、`ExamPracticeSystem.md`、`FutureImprovements.md`（Q143）、`R11S3AcceptancePlan.md`、上轮 `AiFoundationFixVerification1948006_20261023.md`。无业务、测试、迁移或部署配置修改，未提交、推送、合并。

下一步：**修 Q143 → 冻结干净候选 → 重出 Schema v2 真包 → 无预装镜像目标环境禁 build/pull 验证 vector、030→044、用户保留与恢复 → 补当前候选核心浏览器、容量、监控、灰度与签字 → 再决定主线合并和真实数据切流。**文档检查通过：`git diff --check`、8 文件新增入口链接、差异及新报告空白、Q143 唯一性、Q142 移动归档和 §3.85 唯一性。本轮仅更新文档，未提交。
