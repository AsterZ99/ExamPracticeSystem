# AI 基础建设施工进度

> - 文档状态：**P0 与 P1 已实现**（AC-AI-01 前半句 ✅、AC-AI-02 ✅、AC-AI-03 ✅（Q72 整改后恢复）、
>   AC-AI-04～07 已测场景通过、AC-AI-08 ✅ 完整判定（Q73 整改后恢复））；**P2 服务层已实现**（§3.13；AC-AI-09～13 代码侧就绪，
>   其中 09 卡外部输入、14 卡容量基线，未判通过）；**P3 MCP 只读面已实现**
>   （§3.14；AC-AI-15～19 有自动化测试，20 的完整判定属 P4）；
>   生产 db 底座**已选型并验证**（§3.10、§5.1）；
>   2026-09-23 静态审计发现 Q51～Q58，结论与整改顺序见 [AiFoundationAuditReport.md](AiFoundationAuditReport.md)
> - 施工分支：`feature/ai-foundation`（自 `main@f6b47cd` 切出；本轮之前的提交是 `548dda9`）
> - 施工基线：`AiMcpIntegration.md`（本文件只记录**实际做了什么、实测到什么**）
> - 2026-09-24 第二轮审计见 [AiFoundationReauditReport.md](AiFoundationReauditReport.md)：Q59～Q64 待处理；上轮整改的典型路径已落地，完整并发与协议边界仍需复核
> - 2026-09-24 第三轮审计见 [AiFoundationThirdAuditReport.md](AiFoundationThirdAuditReport.md)：Q65～Q69 待处理；Q59/Q60/Q61/Q63 的指定整改不等于完整运行边界通过（**Q65～Q69 已于同日整改落地，见 §3.20**）
> - 2026-09-24 第四轮审计见 [AiFoundationFourthAuditReport.md](AiFoundationFourthAuditReport.md)：Q70～Q71 **已于同日整改落地（见 §3.22）**；AC-AI-08 的完整判定仍暂缓（余下前提是双 worker 全链路故障注入演练，属启用侧）
> - 2026-09-24 第五轮审计见 [AiFoundationFifthAuditReport.md](AiFoundationFifthAuditReport.md)：复核 `74cf173`，Q70/Q71 指定路径代码侧已收口；未发现新的高置信度代码缺陷，AC-AI-08 全链路验收仍待完成
> - 2026-09-24 AC-AI-08 双 worker 全链路演练记录 10 项 PASS（§3.24）；复评发现 Q72～Q74，**已测路径通过，完整覆盖判定暂缓**（§3.25）。生产三个 AI 开关仍保持 `false`
> - 2026-09-24 **Q72～Q74 已于同日整改落地（§3.26）**：隔离守卫前置 + 两类冻结分支确定性重跑 14 项判定全 PASS，**AC-AI-03/08 恢复无保留判定**。生产三个 AI 开关仍保持 `false`
> - 2026-09-24 MCP 服务 Agent 实测（§3.27）：真实 uvicorn 子进程 + JSON-RPC 客户端，T1～T10 共 15 项判定全 PASS。**这不是生产启用**：桩 embedding、实例只绑 127.0.0.1，生产 `MCP_ENABLED` 仍为 `false`
> - 2026-09-24 MCP **自由接入**实测（§3.28）：独立子代理只拿端点+令牌+自然语言任务，自主发现工具并完成「题库识别 → 能力判定 → 检索 → 读取 → 报告」闭环，10 次 RPC 审计对账一致、零越界、令牌零泄露
> - 2026-09-24 **P4 开工（§3.29）**：迁移 `037` 四张表 + 工具面扩至 10 个 + scope 层级 + 两层同源校验 + 双幂等；施工门禁已归档，完整判定待复核
> - 2026-09-24 **第七轮审计（§3.30）**：Q72～Q74 指定整改维持关闭；P4 新发现 Q75～Q79，AC-AI-21～27 完整判定暂缓，生产 AI 开关继续关闭
> - 2026-09-24 **第七轮整改（§3.31）**：Q75～Q81 按审计指定顺序落地——PG json 统计、排名前快照、服务端单调游标、SAVEPOINT 并发幂等 + 迁移 `038`、after 白名单与服务端 before、文档同步、harness 定向清理；隔离 PG 真实闭环 + 双连接并发 6 项全绿。完整判定待审计复核
> - 2026-09-25 **第八轮审计（§3.32）**：复核 `ad2bf66`，新增 Q82～Q87；Ruff 归档有 3 个 F401，P4 整体判定继续暂缓，生产开关保持关闭
> - 2026-09-25 **第八轮整改（§3.33）**：Q82～Q87 按审计指定顺序落地——确认制游标（丢页可恢复 + finish 重放，迁移 `039`）、Ruff 证据更正（§3.31 更正记录）、harness 清理属主标记 + 候选链先清、after 嵌套结构校验、PG 聚合统计、快照分母冻结；真库故障注入/清理/聚合/删题用例全绿。完整判定待审计复核
> - 2026-09-26 **第九轮审计（§3.34）**：复核 `23a4801` 的 Q82～Q87 整改，新增 Q88～Q92；P4 整体与 AC-AI-36 真实续跑判定暂缓，生产开关保持关闭
> - 2026-09-26 **第九轮整改（§3.34）**：Q88～Q92 按审计指定顺序落地——终态取页门控（RUN_CLOSED）、同 run 并发取页 `FOR UPDATE` 行锁、finish 只读校验先于赋值 + MCP 错误路径回滚、成员快照表（迁移 `040`）、harness T11 真实 HTTP 断线续跑六步取证（22 项 PASS）。完整判定待审计复核
> - 2026-09-28 **第十轮审计（§3.35）**：复核 `35124c9` 的 Q88～Q92 整改，新增 Q93～Q95；P4 整体与 AC-AI-36 真实 Agent 判定暂缓，生产开关保持关闭
> - 2026-09-28 **第十轮整改（§3.35）**：Q93～Q95 按审计指定顺序落地——取页/收尾/候选提交统一到 `_lock_run`（run 行 FOR UPDATE）事务边界、锁后重检状态；启动快照单语句化、总数从成员行派生（无新迁移，head 保持 040）；真库新增 4 项双连接/并发用例。完整判定待审计复核
> - 2026-09-28 **第十一轮审计（§3.36）**：复核 `5135c79` 的 Q93～Q95 整改，新增 Q96～Q97；P4 整体判定暂缓，生产开关保持关闭
> - 2026-09-28 **第十一轮整改（§3.36）**：Q96——惰性过期改条件 UPDATE（status='running' 且活动时间等于读到值），锁外路径不再可能覆盖并发终态/活动更新，真库三分支用例取证；Q97——并发用例全部改确定性交错（事件 + pg_blocking_pids 锁等待观测 + 线程异常收集 + 移库账目），两种获锁顺序覆盖。无新迁移（head 保持 040）。完整判定待审计复核
> - 2026-09-29 **第十二轮审计（§3.37）**：复核 `c470269` 的 Q96～Q97 整改；Q96 原缺陷收口、Q97 锁竞争补证有效，启动移库交错仍待确定性取证；P4 整体判定暂缓
> - 2026-09-29 **第十二轮整改（§3.37）**：Q97 启动快照缺口补证——锁等待观测升级双身份绑定（阻塞方 PID + 目标表未授予锁），Q93/Q94 四处调用点绑定持锁方 PID；新增三场景确定性双连接屏障用例（移库提交在成员 INSERT…SELECT 前 / 后 / 语句中），成员集合与总数/上界逐场景断言完整快照。无新迁移（head 保持 040）。完整判定待审计复核
> - 2026-09-29 **第十二轮整改验收（§3.38）**：`ff1d0aa` 的 Q97 补证按判据通过；独立隔离库 P4 真库 18 passed、全量 753 passed / 23 skipped，Ruff/compileall/vue-tsc 通过；P4 其他 AC 继续逐条签收
> - 2026-09-29 **验收证据限度收口（§3.38）**：按验收 §3 建议把场景 3 升级为**双题反向移库**精确断言（93005 移出 + 93999 移入成为新上界），多题并发变动下的「无混合快照」有独立确定性证据。无新迁移（head 保持 040）
> - 2026-09-29 **P5 审核链开工 + AC-AI-36 自主恢复演练（§3.39）**：迁移 `041` 正式引用表、`ai_review` 服务/REST/前端页、SQLite 13 项 + 真库 3 项全绿；`mcp_agent_recovery_drill.py` 六步取证 J1～J6 全 PASS（工具自发现、两处真实断线、status+cursor 自主恢复、幂等重放、收尾完整、DB 级无重复候选）。AC-AI-14 容量基线脚本同日落地并实测（§3.39）
> - 2026-09-29 **P5 独立验收（§3.40）**：全量 769 passed / 23 skipped、容量 2/2、HTTP 恢复 6/6；独立复现 Q98～Q100 并确认 Q101～Q103，**P5 整体不签收**。AC-AI-14/36 仅已测合成基线/预设客户端路径通过，真实模型/外部 Agent 证据待补。
> - 2026-09-29 **第十三轮整改（§3.41）**：Q98 审批行锁（题目 `FOR UPDATE` 固定锁序 + 锁内重算哈希，批量按题目 ID 排序处理）、Q99 引用有效性前置复核（快照归属 + 版本归属 + 绑定启用，改题前零部分写入，解绑/重挂/恢复四态真库用例）、Q100 批量 run 归属校验、Q101 前端数组编辑、Q102 正式引用受控读取 + 展示、Q103 服务端筛选与双分页。无新迁移（head 保持 `041`）。完整判定待审计复核。
> - 2026-09-29 **第十三轮整改独立审计（§3.42）**：原 Q98/Q99 的指定场景已修、Q100～Q102 通过；新增 Q104（同 item 并发终态覆写）、Q105（引用校验后 chunk 变更）、Q106（重复批量 ID 漏报成功并跳过缓存失效），Q103 批次/题库筛选仍缺。P5 整体不签收。
> - 2026-09-29 **第十四轮整改（§3.43）**：Q104——锁后候选改 `populate_existing=True` 强制刷新 + 返回值 status 在 commit 前捕获，同 item accept/accept、accept/reject、单项/批量四形态真库用例；Q105——**迁移 `042`**（暂存引用记录提交时 chunk_content_hash），`_ensure_citations_current` 按 ID 排序锁 chunk 行 + 锁内哈希比对，先改后审/先审后改双顺序真库用例；Q106——入口拒绝重复 item ID（`DUPLICATE_ITEM_IDS`），纯重复/混合/合法批次 + 缓存 spy 用例；Q103——batch_id 筛选（API + `GET /ai-review/batches` 端点）与页面批次下拉、题库筛选。完整判定待审计复核。
> - 2026-09-30 **第十五轮整改（§3.46）**：按审计指定顺序 Q107 → Q110 → Q109 → Q108 → Q105 落地，无新迁移（head 保持 `042`）。Q107——旧候选 `chunk_content_hash IS NULL` 拒绝（`CITATION_HASH_MISSING`，409），候选保持 pending、零部分写入，受控流程为驳回后重新提交；Q110——摘录真实性双防线（提交侧 + 审批侧共享 `_excerpt_issue`：剥首尾省略号后核心必须逐字连续子串），空/内部省略号/非子串分别 `CITATION_EXCERPT_EMPTY`/`CITATION_EXCERPT_MISMATCH`；Q109——二次接受**替换**已存在引用行的 `excerpt`/`source_version_id`，响应新增 `citations_updated`；Q108——题库筛选独立于 run 视图（有值时隐藏批次下拉、请求不带 run_id/batch_id、批量按钮禁用），候选/正式表补原文预览列；Q105——锁等待证据改用 `pg_blocking_pids` 探测连接轮询（替代 sleep），并修复被观测线程 pid 未就绪的竞态。完整判定待审计复核。
> - 2026-09-30 **第十六轮整改（§3.48）**：Q111——正式引用集合语义定案为**当前依据集合**：接受候选在同一审批事务内**替换整题引用集合**（删本次未使用的旧行、同键替换、新键插入），新增 `citations_removed` 上报（单项/批量 REST），换用不同 chunk 的两车道回归全绿；Q112——`loadProposals()` 递增请求序号守卫（发请求与清空视图都推进序号），乱序晚到响应不再覆盖当前视图，组件用例 +2（共 5 项）。无新迁移（head 保持 `042`）。完整判定待审计复核。
> - 2026-09-30 **第十八轮独立审计（§3.51）**：Q113/Q114 指定复现场景通过；真库复现 Q115：无引用 `format_fix` 经普通接受或编辑后接受改答案 A→B，正式引用仍支持 A。AC-AI-32 与 P5 整体不签收。
> - 2026-10-01 **第十八轮整改（§3.52）**：Q115——提交与审批两层按**实际变更字段与变更后内容**执行同源证据规则：无引用候选改动 `answer`/`explanation`/`options`（after 值与当前题值实际不等才计变更）即 `CITATION_REQUIRED_FOR_EVIDENCE`；`accept_edited` 按 `edited_after` 终稿重判；拒绝时题目与正式引用零部分写入，批量路径 SAVEPOINT 逐项隔离。SQLite 4 项 + 真库 A→B 全链回归（普通接受/编辑后接受/批量）。无新迁移（head 保持 `042`）。完整判定待审计复核
> - 2026-10-01 **第十九轮独立审计（§3.53）**：Q115 答案/解析/选项指定边界通过；真库复现 Q116，无引用 `format_fix` 可把牛顿定律题干改成质能方程，仍继承牛顿定律正式来源。AC-AI-32 与 P5 整体不签收。
> - 2026-10-01 **第十九轮整改（§3.54）**：Q116——`content` 按**潜在事实字段**纳入同源证据判定：无引用候选只允许服务端可机械判定的**纯排版变换**（NFKC 宽度折叠 → 去空白/标点后信息字符与数字串切分一致，保留数学/单位符号），其余题干改写与证据字段同等要求 citation；提交与审批（含编辑后接受、批量、旧候选）同源复拦，拒绝时题目与正式引用零部分写入。SQLite 提交/普通接受/编辑后接受/批量/旧候选 + 真库三形态回归。无新迁移（head 保持 `042`）。完整判定待审计复核
> - 2026-10-03 **第二十轮独立审计（§3.55）**：Q116 改字/改考点指定路径通过；真库复现 Q117：无引用候选可删除温度负号并继承旧正式来源，纯函数还将 `2²`→`22` 判为排版。AC-AI-32 与 P5 整体不签收。
> - 2026-10-03 **第二十轮整改（§3.56）**：Q117——"纯排版"收紧为**安全变换白名单**（宽度折叠仅全角 ASCII 变体 U+FF01–U+FF5E + 空白/句读装饰的上下文忽略），负号、上标/下标、数学式（阶乘）与单位连字保留语义：删负号/折上标的题干改写两层同源要求 citation。SQLite 纯函数 13 例 + 审计复现路径、真库 `-5°C` 三形态回归。无新迁移（head 保持 `042`）。完整判定待审计复核
> - 2026-10-04 **复核前自查加固（§3.57）**：同类 NFKC 扫雷——哈希归一化 `source_extract.normalize_for_hash` 收窄为与 Q117 同一条白名单（全角 ASCII 宽度折叠 + 空白折叠，不再广义 NFKC），`℃`/`²` 等兼容折叠改按内容变化处理；Q117 白名单边界用例 13→19 例，哈希补 3 例兼容折叠反例与表意空格容差。门禁 808 passed / 23 skipped / 266 subtests。非审计要求，判定权在审计方。
> - 2026-10-04 **第二十一轮独立审计（§3.58）**：Q117 删负号/折上标指定路径通过，哈希归一化收窄方向合理；真库复现 Q118：无引用候选删除 `(5)!` 的阶乘符号并继承旧正式来源。AC-AI-32 与 P5 整体不签收。
> - 2026-10-04 **第二十一轮整改（§3.59）**：Q118——「纯排版」的 `！？!?` 保留条件补**表达式符号语境**（`ai_audit._expression_context`）：任一最近非空白邻居为 ASCII 字母/数字、**任意**数字（含 `٥`/上标 `²`/下标 `₂`）、非 CJK 字母（`α`）即按符号保留；**仅 `!`** 追加表达式符号规则——邻居命中括号与比较/数学运算符 `)]}=<>+-*/^%`（frozenset）即保守保留（阶乘 `(5)!`、不等号 `(5)!=120`、句中括注后 `！`）；`?` 不套用（括注后 `（已修正）？` 仍是断句装饰，非对称设计）。CJK 邻接与句末照旧忽略；提交/审批两层同源不变、拒绝零部分写入。SQLite 白名单表 +6 反例/+3 正例与阶乘复现路径、真库新增 `(5)!` 三形态（提交/普通接受双拒零写入、白名单变换放行且来源保留）、Q117 真库夹具初始来源改为与题干匹配（专用 chunk 93153）。门禁 810 passed / 23 skipped / 275 subtests、前端 102 passed；无新迁移（head 保持 `042`）。完整判定待审计复核
> - 2026-10-04 **第二十二轮整改（§3.61）**：Q119——`！？!?` 判定翻转为**默认保留**，断句装饰例外收窄为两条（左邻 CJK 汉字；全角 `？` 且左邻全角 `）`）；`!`/`！` 表达式符号邻接集合补入开括号（`!(x)`）；判定基于**原字符**（不先宽度折叠），保留字符输出时才折叠，避免全角/ASCII 区别被提前抹掉。SQLite 白名单表 +3 反例/+3 正例与 `(a)?`/`!(x)` 专用拒绝用例、真库六形态（提交/旧候选接受/编辑后接受/批量拒绝与零部分写入 + 白名单放行且 93155 保留）。门禁 812 passed / 23 skipped / 281 subtests、前端 102 passed；无新迁移（head 保持 `042`）。完整判定待审计复核
> - 2026-10-21 **Q124/Q125/Q126 整改（§3.75）**：`OPTIONS_EMPTY` 选择题恒定误报修复（options 规则层双形态，
>   落库保持提交形态）；引用相关性最低判据 `CITATION_IRRELEVANT`（摘录∪chunk 正文与题面零重叠才拒，
>   跨书写系统跳过判定、同脚本英文虚词不计内容片段，提交/审批两层同源、零部分写入）；MCP
>   `submit_audit_proposals` inputSchema 自描述元素契约 + options 读写口径收口。门禁 750 passed /
>   135 skipped / 210 subtests；无新迁移（head 保持 `044`）。完整判定待审计复核
> - 2026-10-21 **MCP 仿真题库端到端实测（§3.76）**：新建仿真库 `exam_system_sim`（head `044`），4 份 DOCX
>   走真实抽取管线（无 embedding）产 13 chunk、4 题（选择题 list options）交外部 Agent 走完 MCP 闭环。
>   复核：Q124 页面 4 题 `rule_issues` 全空；Q125 跨域引用两层 `CITATION_IRRELEVANT` 且零写入；跨语言引用
>   成功暂存；Q126 下 Agent 32 次调用零 `INVALID_INPUT`。新发现登记 Q133（契约自描述缺口）、Q134（无
>   embedding 时跨语言检索盲区）。本轮未改代码
> - 2026-10-21 **Q133 契约收口（§3.77）**：`validate_question_candidate` 与 submit 共用同一份候选/引用
>   schema（validate 不再空壳）；`citations.required` 补 `excerpt`、省略号规则明确；`answer`/`kind`/
>   `suspected_issue`/`after`/`limit` 语义澄清；`summary` 原样回显；`search_bank_sources` 三个
>   `unavailable` 分支统一信封、未知 `mode` 报 `INVALID_INPUT`。门禁 764 passed / 135 skipped /
>   210 subtests；无新迁移（head 保持 `044`）。完整判定待审计方复核
> - 2026-10-22 **主线准入 P1 整改（§3.79）**：Compose db 接入 Alpine+pgvector 0.8.6 底座（生产副本
>   030→044 验证、CI production-image 回归）；AI 选择题正式写入规范化（字母→原文、dict→list，
>   复用 answers 契约）；CI 数据库容器/端口按 job 唯一、新增 AI 真库车道。门禁 769 passed（默认）/
>   881 passed（AI 真库）；无新迁移（head 保持 `044`）
> - 2026-10-22 **整改独立复核（§3.80）**：881 passed / 23 skipped / 255 subtests；Q135 接线/指定迁移、Q136 原反例通过。新增 **Q139/Q140（P1）**：答案重复规范化导致无引用改错答案、离线出包仍交付旧数据库镜像。主线/上线测试准入仍暂缓
> - 2026-10-22 **主线准入复核整改（§3.81）**：Q139 答案规范化改为原文优先且幂等、审批只算一份最终载荷；
>   Q140 出包 Schema v2 携带 pgvector 数据库镜像并纳入校验/演练。门禁 782 passed（默认）/
>   894 passed（AI 真库）；无新迁移（head 保持 `044`）
> - 2026-10-23 **上线测试准入独立检核（§3.82）**：894 passed / 23 skipped / 266 subtests；Q139 单选、Q140 三镜像包指定路径通过。新增 Q141 多选答案漂移、Q142 数据库镜像未绑定最终 Compose/发布（均 P1）；主线/真实数据上线测试暂缓，独立预发布可继续
> - 2026-10-23 **上线测试准入复核整改（§3.83）**：Q141 多选答案逐项原文优先且幂等（真库 9/9）；
>   Q142 出包读取 `.env`、发布入口核对数据库镜像引用/ID/运行容器。门禁 793 passed（默认）；
>   无新迁移（head 保持 `044`）
> - 2026-10-23 **1948006 独立复核（§3.84）**：905 passed / 23 skipped / 266 subtests；Q141 指定回归关闭，Q142 原四拒绝通过但 `.env` 合法语法/空进程覆盖仍与实际 Compose 不一致（P1），真实数据上线测试准入继续暂缓
> - 2026-10-23 **2de2705 独立复核（§3.85）**：909 passed / 23 skipped / 266 subtests；Q142 八类真实 Compose 对照通过并归档；新增 Q143 / P2（渲染非零退出码被吞）。真实包/上线验收仍未完成
> - 2026-10-23 **Q143 整改（§3.86）**：发布入口先检查 Compose 渲染退出码再解析，完整 JSON 的非零退出
>   也会拒绝。门禁 799 passed（默认）/ 911 passed（AI 真库）；无新迁移
> - 2026-10-23 **下一版打包路线（§3.87）**：当前候选维持三镜像 + source 包先上线；下一版改为
>   项目单镜像 + pgvector PostgreSQL 镜像两包（manifest v3），详见 Q144
> - 2026-10-23 **线上原地副本演练脚本（§3.88）**：`scripts/onsite_014_copy_drill.sh` 在生产机原地完成
>   起点→head 升级与备份回滚演练，数据不出机；已在本机 030 实例实跑通过
> - 2026-11-26 **Q145 整改（§3.89）**：发布入口新增 `--expect-revision`（默认 014，透传且不放宽校验）；
>   非 014 起点实例可走同一车道。门禁 803 passed（默认）
> - 最后更新：2026-11-26

---

## 1. 本文件的作用

`AiMcpIntegration.md` 是施工基线（应该做成什么样），本文件是施工台账（实际做成什么样、证据在哪）。
每个阶段收工时同步更新：改动文件清单、检查命令与结果、AC 映射、风险与未解决问题。

施工权限与边界见 `AiMcpIntegration.md` §1.1；本分支上的所有改动**不进入发布候选**，
`main` 的 `R11-S3` 冻结项与 Alembic head `030` 保持不变（见 §6.4 实测复核）。

---

## 2. P0 范围与完成度

P0 定义见 `AiMcpIntegration.md` §15（完成条件 AC-AI-01～03）。

| P0 事项 | 状态 | 证据 / 缺口 |
|---|---|---|
| pgvector 测试环境 | **已完成** | 独立 compose 项目 + 入口守卫脚本，实跑通过（§3.4） |
| PostgreSQL 16 数据目录兼容 | **已验证** | 现有 pgdata 的一致性物理副本在 pgvector 镜像上 2 秒就绪（§3.1） |
| 扩展安装 | **已完成** | `CREATE EXTENSION vector` 成功，pgvector `0.8.6`（§3.2、§3.5） |
| 向量维度前置条件 | **已验证** | `halfvec` 类型与 `hnsw` 索引 AM 均存在（§3.2），2560 维可存 |
| 隔离数据库保护（AC-AI-03） | **已完成** | compose 级隔离 + 三层脚本守卫 + 35 项单测（含负路径）；生产库未发布到宿主（§3.4、§3.6） |
| 迁移 / downgrade 策略 | **已完成（口径内）** | `030 → 029 → 030` 往返 + 扩展与哨兵数据无损，判据 a/b/c/d 全过（§3.5） |
| 文件存储临时目录与测试清理 | **已完成** | `storage.py` 临时根 + 断言式清理，9 项单测（§3.6） |
| **换底座后的文本排序语义**（新发现） | **风险已定性，处置未决** | §3.3、§5.1 |

P0 的「完成」是**口径内完成**，不是 AC 全绿：
`AC-AI-01` 的后半句（真实数据不变化）与 `AC-AI-02`（关闭开关后仍可运行）都需要
**真实数据副本**和**首次 AI 迁移**才能验，二者的前置都在 P0 之外（见 §4、§9）。

---

## 3. 实测记录（WSL 侧）

### 3.1 现有数据目录跨底座接管（2026-09-22，§14.2 的核心动作）

做法：**不停源实例**，用 `pg_basebackup` 从运行中的 `exampracticesystem-db-1`
取一份崩溃一致性物理副本，放进隔离卷，用 `pgvector/pgvector:pg16` 直接启动。

| 项 | 源 | 副本/隔离实例 |
|---|---|---|
| 镜像 | `postgres:16-alpine` | `pgvector/pgvector:pg16`（`sha256:ccc6e83d…`） |
| 底座 | `x86_64-pc-linux-musl`（Alpine 15.2.0 编译） | `x86_64-pc-linux-gnu`（Debian 12.2.0 编译） |
| 版本 | PostgreSQL 16.15 | PostgreSQL 16.15 |
| 数据目录大小 | 47.2 MB（`pg_basebackup`） | 48 MB |
| 就绪耗时 | — | **2 秒** |
| 迁移版本 | `alembic=030` | `alembic=030` |
| 启动告警 | — | 仅一条启动瞬间的 `FATAL: the database system is starting up`（正常）；**无 collation/locale 告警** |

判据：隔离实例能启动且迁移版本一致 ⇒ 数据目录格式跨底座兼容，`§14.2` 的
「现有 pgdata 升级启动」在本机开发数据上**机制可用**。

⚠️ 本次源库是**空库**（`questions=0 / attempts=0 / banks=0`），因此只证明了
「结构兼容 + 机制跑通」，**没有**证明有真实数据量时的索引与排序等价性 ——
后者必须等 S3-1 拿到线上 014 副本后在同一套流程上补证。

### 3.2 扩展与向量维度前置条件（AC-AI-01 核心）

在隔离实例内执行 `create extension if not exists vector;`：

```
CREATE EXTENSION
ext=vector 0.8.6
halfvec_type_count=1
hnsw_index_am=1
```

结论：`pgvector 0.8.6` 可用，`halfvec` 类型与 `hnsw` 索引 AM 均存在。
这直接落实了 `AiMcpIntegration.md` §18 风险 3 的前置确认 —— `EMBEDDING_DIMENSION=2560`
超出 `vector` 的 2000 维上限，**必须用 `halfvec`**（上限 4000），而 `halfvec` 在本镜像上已确认可用。

### 3.3 ⚠️ 新发现：换底座会**静默**改变文本排序语义

两个底座都自报 `datcollate = en_US.utf8`，但同一批比较表达式的实测结果**不一致**：

| 表达式 | `postgres:16-alpine`（musl） | `pgvector/pgvector:pg16`（glibc） |
|---|---|---|
| `'a' < 'B'` | `false` | `true` |
| `'Z' < 'a'` | `true` | `false` |
| `'ä' < 'z'` | `false` | `true` |
| `'A' < 'a'` | `true` | `false` |
| `datcollversion` | `NULL` | `2.36` |

即：musl 侧的 `en_US.utf8` **实际表现为字节序（C 语义）**，glibc 侧才是真正的 `en_US.utf8` 排序。

为什么这条重要：

1. 现有 pgdata（本机与线上同源，都是 `postgres:16-alpine`）里的**文本 btree 索引**
   是按字节序建的。换到 glibc 底座后，查询的排序语义变了而索引没变 ⇒
   **索引扫描可能给出错误结果**（漏行 / 唯一约束判定漂移），不只是性能问题。
2. 源库 `datcollversion = NULL`，PostgreSQL 因此**不会**报
   `WARNING: database has a collation version mismatch` —— 这是一个**静默**失效：
   不做专项检查就发现不了。

因此「把 db 镜像换成官方 Debian 版 pgvector 镜像」不是一个纯技术细节，
而是**会改变既有文本索引语义**的变更。处置见 §5。

> **注**：P0 的**测试库**用的正是官方 Debian 版 pgvector 镜像，这与「生产换镜像」是两件事 ——
> 测试库每次 `reset` 都是全新空库，没有任何既有文本索引，排序语义无副作用。
> 生产底座选型仍是未决项（§5.1）。

### 3.4 隔离测试库与入口守卫（AC-AI-03 的主体）

`docker-compose.ai-test.yml` —— **独立 compose 项目**，与生产零引用关系：

| 项 | 值 |
|---|---|
| compose 项目 | `epcs-ai-test` |
| 容器 | `epcs-ai-test-db` |
| 卷 | `epcs-ai-test_ai_test_pgdata` |
| 端口 | `127.0.0.1:55436 -> 5432/tcp`（只绑回环） |
| 镜像 | `pgvector/pgvector:pg16@sha256:ccc6e83d6e35e931dc7c5def2022729d5a6c370318d099181995567ff1fb4d6b` |
| 库 / 用户 | `exam_system_ai_test` / `ai_test`（口令是明文的非机密占位，只在本机回环可达） |

即使有人对该文件误执行 `down -v`，也碰不到 `exampracticesystem_pgdata`。

`scripts/ai_test_env.sh`（`up`/`down`/`reset`/`status`/`url`/`psql`）把隔离做成**机制**而不是口头约定：

1. `assert_compose_file` —— 校验**渲染后的**配置（`docker compose config`），项目名与卷名必须精确匹配、
   不得出现生产标识（`exampracticesystem_pgdata` / `exampracticesystem-db-1`）、
   端口必须 `host_ip: 127.0.0.1` 且不得为 `0.0.0.0`；
2. `assert_volume_name` —— 删卷前卷名**逐字符**比对，不做前缀/模糊匹配；
3. 所有 compose 调用显式带 `-f docker-compose.ai-test.yml`，永不读项目根 `docker-compose.yml`。

⚠️ **守卫的第一版是假阳性**：最初 grep 的是 compose **文件原文**，而文件注释里为了说明隔离关系
写了 `exampracticesystem_pgdata` 这个词，于是守卫被自己的注释误伤、直接拒绝启动。
改为校验 `docker compose config` 输出后才正确。
**教训：「生效配置」和「文件里出现过什么词」是两回事，守卫要盯前者。**
第二处同类修正：渲染后 ports 会展开成长语法（`host_ip` / `published` / `target`），
文件里那行 `127.0.0.1:` 字符串在渲染结果中**并不存在**，所以检查的是 `host_ip` 字段本身。

### 3.5 迁移 / 降级演练（§14.2 的判定口径）

`scripts/ai_migration_drill.sh`：`reset → create extension vector → upgrade head → 放哨兵数据
→ downgrade -1 → upgrade head`。

判定口径按 §14.2（**回滚靠功能开关，不是"能降回 0"**），因此判据是四条而非"降级成功"：

| 判据 | 要求 | 实测 |
|---|---|---|
| a | 最新一步 downgrade 必须能执行 | ✅ `030 → 029` |
| b | downgrade **不得**删除 extension | ✅ `vector 0.8.6` 不变 |
| c | 往返不得破坏无关数据 | ✅ 哨兵表 1 行进/出均为 1 |
| d | 往返后版本**精确**回到 head | ✅ `029 → 030` |

实测结果（2026-09-23，**全新空库**）：

```
隔离库       : exam_system_ai_test @127.0.0.1
server       : PostgreSQL 16.15 (Debian 16.15-1.pgdg12+2) x86_64-pc-linux-gnu
collation_actual: 2.36
vector 扩展  : 0.8.6
head         : 030（空库 upgrade ✓ / downgrade -1 ✓ / 再 upgrade ✓）
public 表数  : 19
判据 a/b/c/d : 全部通过
=== DRILL PASSED ===
```

安全边界：脚本 `cwd` 固定为 `backend/`、`DATABASE_URL` 由脚本显式注入、用独立口令与独立 `SECRET_KEY`
起 alembic，**不读仓库根的 `.env`**；执行前先按 `postgresql://*@127.0.0.1:*/exam_system_ai_test`
做身份断言，不匹配立即退出。

这一条同时完成了 AC-AI-01 的前半句「隔离 PostgreSQL 16 可启用 pgvector 并完成 upgrade」。

### 3.6 测试隔离守卫与文件存储临时根

`backend/tests/ai/guard.py`（AC-AI-03 的代码化）：

- 目标数据库必须是**回环主机**（`127.0.0.1` / `localhost` / `::1`）+ 精确库名 `exam_system_ai_test`；
- 命中生产库名 `exam_system`、compose 服务名 `db`、局域网地址一律拒绝；
- 存储根不得等于生产根 `SOURCE_STORAGE_ROOT`、**不得是它的父目录**、不得是容器内 `/data/...` 路径。

守卫是纯字符串/路径判断，**不需要数据库就能单测**，所以负路径可以逐条钉住。

`backend/tests/ai/storage.py`：临时根**先过守卫**（不过则抛错并自行清理），
退出上下文后删除并**断言已删除** —— 删不掉抛 `StorageRootCleanupError`，不允许静默残留；
测试体本身抛异常时同样执行清理。

### 3.7 门禁基线

新增 35 项 AI 测试（`test_isolation_guard.py` 19 + `test_storage_temp_root.py` 9 +
`test_ai_test_env_live.py` 7 项共 8 个用例），全部用 `unittest.TestCase` 风格写，
**pytest 与 `unittest discover` 两条车道都能收集**。

**默认口径**（不注入 `AI_TEST_DATABASE_URL`，真库用例按设计跳过）：

| 车道 | 本次（2026-09-23） | 上一条基线 | 增量 |
|---|---|---|---|
| pytest | **271 passed / 31 skipped / 97 subtests** | 244 / 23 / 97 | +27 / +8 / 0 |
| unittest discover | **298 OK（29 skipped）** | 263 OK（21 skipped） | +35 / +8 |
| ruff（`check app tests ../scripts`） | All checks passed | — | — |
| compileall app | rc 0 | — | — |
| vue-tsc | rc 0 | rc 0 | 前端零改动 |
| Vitest | 89 passed | 89 passed | 前端零改动 |

**注入 `AI_TEST_DATABASE_URL="$(bash scripts/ai_test_env.sh url)"` 后**：

| 车道 | 结果 |
|---|---|
| `pytest tests/ai` | **35 passed**（8 项真库用例真实执行） |
| pytest 全量 | 279 passed / 23 skipped / 97 subtests |
| unittest discover | 298 OK（21 skipped） |

增量自洽：244 + 27 = 271（默认口径），271 + 8 = 279（注入后）；
skipped 31 = 23 + 8，注入后回落到 23。

### 3.8 生产侧零影响复核

| 复核项 | 结果 |
|---|---|
| 生产容器 | `backend-1` / `frontend-1` / `db-1` 全程 Up 10 小时，未重启 |
| `main` 分支 | 仍为 `f6b47cd`，本轮零提交 |
| 生产卷 | `exampracticesystem_pgdata` 存在且未被动过 |
| 生产库端口 | `docker port exampracticesystem-db-1` **输出为空**（未向宿主发布端口） |
| AI 迁移 | 无（`main` 的 Alembic head 仍是 `030`） |
| 生产 compose | 仅 backend 服务增加 4 个默认 `false` 的变量 |

### 3.9 一处环境坑（已记入 `docs/DEVELOPMENT.md`）

⚠️ **env 前缀只作用于同一条命令**：写成
`DATABASE_URL=… python -m compileall app && python -m pytest` 时，`pytest` 拿不到那几个变量，
收集阶段直接报 2 个 Settings 校验错误（缺 `DATABASE_URL` 与 `SECRET_KEY`，
`ADMIN_PASSWORD` 由 `tests/conftest.py` 兜底）。每条命令各自带前缀，或先 `set -a; . .env; set +a`。

---

### 3.10 生产底座选型：自建 Alpine 等效 pgvector 镜像（2026-09-23）

§3.3 的结论是「换到 glibc 底座会**静默**改变文本排序语义」。既然不能换底座，
就让 pgvector **长在原来的底座上**：`docker/pgvector-pg16-alpine/` 走多阶段构建，
builder 在 `postgres:16-alpine` 里编译 pgvector 0.8.6，final 用**同一个**镜像、只拷产物。

| 项 | 值 |
|---|---|
| 镜像 tag | `epcs-postgres-pgvector:16-alpine-0.8.6` |
| 镜像 ID | `sha256:4853d463…`（**跨构建恒定**，见下） |
| 底座 | `postgres@sha256:721873c3…`（与生产 `postgres:16-alpine` 同一摘要） |
| PostgreSQL | 16.15 on `x86_64-pc-linux-musl` |
| pgvector | 0.8.6（源码 tarball sha256 `10bf9938…` 固定） |
| 体积 | **420MB，与底座完全相同**（官方 Debian 版 pgvector 是 621MB） |
| 编译工具残留 | 无（多阶段，final 里没有 gcc / make / clang） |

底座是 `--with-llvm` 编的，所以 builder 里额外装了 `clang21` + `llvm21-dev`，否则 PGXS
不产 bitcode、会与官方镜像产生差异；实测 bitcode 已按 PG 约定装到 `lib/postgresql/bitcode/vector/src/`。

**A/B 对照**（`scripts/pg_base_image_ab.sh`，源库全程只读）：取一份 `pg_basebackup`
一致性副本 → 分别挂给「生产底座镜像」和「候选镜像」两个隔离实例 → 两边建**完全相同**的
文本数据与 btree 索引 → 逐项比对：

| 对照项 | 生产底座 | 候选镜像 | 源库 |
|---|---|---|---|
| `a<B / Z<a / A<a / ä<z / _<a / 1<9` | false/true/true/false/true/true | 同上 | 同上 |
| `datcollate / datctype` | en_US.utf8 / en_US.utf8 | 同上 | 同上 |
| `datcollversion / actual` | NULL / NULL | NULL / NULL | NULL / NULL |
| `ORDER BY t` | `-,1,A,AB,B,Z,_,a,ab,z,Ö,ß,ä` | 完全相同 | — |
| `t > 'M'` / `t between 'A' and 'z'` | 一致 | 一致 | — |
| **索引路径 vs 顺序扫描** | 一致 | 一致 | — |
| public 表数 / `alembic_version` | 20 / `030` | 20 / `030` | `030` |

⇒ **三方排序语义一致**，换底座的风险被**消除**（不是"迁就着用"，是让语义根本没变）。
其中 `index_vs_seqscan=一致` 最关键 —— 它正是「换底座后文本索引静默漏行」那个风险点。
同时确认 `vector 0.8.6` 可用、`halfvec` 与 `hnsw` 都在。

**可复现性上有个坑**：BuildKit 默认会额外导出一个 attestation manifest（内含**构建时间戳**），
而 `docker image inspect .Id` 报的正是 manifest list 摘要 ⇒ 即使所有层都命中缓存、
文件系统逐字节相同，**每次构建的 `.Id` 都不一样**。实测：两次构建的
`exporting manifest` 与 `config` 摘要完全一致（`4853d463…` / `4960a7a8…`），
但 `.Id` 从 `e26e7bd7…` 变成了 `5bd44e48…`。本项目发布链要按「镜像 ID + baked commit」
双比对，一个会漂的 ID 会直接毁掉可复现性，故构建时加 `--provenance=false`：
现在 `.Id == 平台 manifest 摘要`，连续两次构建实测恒定为
`sha256:4853d463fa1fd377527a8de82cb6c441142188e8b474be8da5efc55c2e91bb49`。

⚠️ **本次改变了什么 / 没改变什么**：只新增了一个**未被任何 compose 引用**的镜像。
`docker-compose.yml`、运行中的 db 容器、`exampracticesystem_pgdata` 全部未动
（A/B 脚本结尾自检容器列表逐字符一致）。回滚 = `docker image rm` 掉它，别处什么都不用做。

⚠️ **保留项**：A/B 用的是**合成文本数据**（源库是空库），它证明的是「排序/索引语义等价」，
**不是**「生产数据量下的表现」。S3-1 拿到线上 014 真实副本后，必须在同一脚本上再跑一次。

### 3.11 P1 实现与实测（2026-09-23）

**做了什么**（`feature/ai-foundation` 分支）：

| 层 | 交付物 |
|---|---|
| 迁移 | `alembic/versions/031_ai_source_library.py` —— §5 的五张表；`source_documents.current_version_id` 与版本表互为外键，用 `use_alter=True` 延后建约束 |
| 模型 | `app/models/source_document.py`（含 `SourceDocumentVersion`）、`bank_source_version.py`、`source_chunk.py`、`ai_job.py` |
| 存储 | `app/services/source_storage.py` —— 内容寻址键、三重校验、OOXML 成员校验、ZIP 炸弹检查、原子写入与自愈 |
| 抽取 | `app/services/source_extract.py` —— PDF 按页、DOCX 按标题/段落/表格单元格，§6.3 分块与归一化内容哈希 |
| 队列 | `app/services/ai_jobs.py` —— `SKIP LOCKED` 领取、心跳回收、独立事务、状态由计数推导 |
| 领域 | `app/services/source_documents.py` —— 版本登记/去重/分块落库/绑定/抽取任务体 |
| 接口 | `app/api/v1/source_documents.py`（10 个端点）、`app/schemas/source_document.py` |
| 前端 | `frontend/src/pages/admin/AdminSourceLibrary.vue` + 路由 `/admin/source-library` + 后台菜单项 |
| 依赖 | `pypdf==6.19.0`（BSD-3-Clause，纯 Python，无强制传递依赖） |

**实测到什么**：

| 验证项 | 命令 | 结果 |
|---|---|---|
| 迁移演练 | `bash scripts/ai_migration_drill.sh` | **DRILL PASSED**：head `031`、公有表 19 → **24**、`031 → 030 → 031` 往返干净、判据 a/b/c/d 全通过、哨兵数据与 extension 未受影响 |
| 生产基线升级车道 | `INTEGRATION_DATABASE_URL=… pytest tests/test_postgres_migration_lanes.py` | **4 passed** —— `014 → head` 与 `023 → head` 两条车道（**含 031**）保住全部行数、分数与快照字段，重复关联车道仍按既有语义中止后可恢复 |
| 端到端冒烟（真库） | `/tmp/smoke_pipeline.py` | 覆盖 AC-AI-04/06/07/08：上传→登记→排队→抽取→分块；同哈希第二次上传 `reused=True` 且只 1 行版本；PDF 每页一块、无跨页合并；重跑保留 chunk ID；新版本不覆盖旧版本；**两线程 Barrier 竞争下同一条任务只被领取一次**（`[('racer-1', None), ('racer-0', 3)]`）；坏任务与好任务互不影响 |
| 门禁（默认车道） | `pytest -q` | **384 passed / 40 skipped / 107 subtests** |
| 门禁（注入隔离测试库） | `AI_TEST_DATABASE_URL=… pytest -q` | **401 passed / 23 skipped / 115 subtests** |
| 门禁（AI 车道，含真库） | `AI_TEST_DATABASE_URL=… pytest tests/ai -q` | **157 passed / 18 subtests** |
| 门禁（unittest） | `python -m unittest discover -s tests -t .` | **Ran 420 — OK (skipped=21)** |
| 门禁（静态） | `ruff check app tests ../scripts` / `compileall` | `All checks passed!` / rc 0 |
| 前端门禁 | `npm run type-check` / `npm test` / `npm run build` | vue-tsc 退出 0 / **89 passed** / 构建成功 |

**P0 基线对比**（同一台机器、同一 `.venv`）：

| 指标 | P0 基线 | P1 之后 | 差值来源 |
|---|---|---|---|
| pytest 默认车道 | 271 passed / 31 skipped / 97 subtests | **384 / 40 / 107** | 新增 `tests/ai` 五个文件；跳过的 9 项是真库用例与集成车道 |
| pytest 注入隔离库 | 279 passed / 23 skipped / 97 subtests | **401 / 23 / 115** | 同上 |
| unittest | 298 OK (29 skipped) | **420 OK (21 skipped)** | 新增用例；跳过数下降是因为守卫用例不再需要额外前置 |
| ruff / 前端 | 全绿 | 全绿 | — |

**本轮踩到并修掉的两个真问题**（都不是测试写法问题，是代码/口径问题）：

1. **`extract_docx` 会漏掉最常见的损坏形态。** python-docx 对损坏容器抛
   `zipfile.BadZipFile`，而它**直接继承 `Exception`，不是 `OSError`**；原先的
   `except (PackageNotFoundError, ValueError, KeyError, OSError, AttributeError)` 捕不到它，
   结果是 500 冒到接口层而不是结构化的 `SOURCE_EXTRACT_FAILED`。已显式加入捕获。
2. **SQLite 车道对 `bigint PK` 无法自增。** SQLite 只对 `INTEGER PRIMARY KEY` 自增
   （rowid 别名）；§5 规定的是 `bigint PK`，所以模型不能改。仓库里之所以没踩到，
   是因为 `answer_facts` 的 sqlite 用例**全部显式传 id**，而它的生产写入方
   （`app/services/answer_facts.py`）根本没有 sqlite 用例 —— 是块空白而非约定。
   处置：新增测试侧垫片 `tests/ai/sqlite_compat.py`，只把 SQLite 方言的 `BigInteger`
   渲染成 `INTEGER`（PostgreSQL 侧仍 `BIGINT`，生产模型零改动）。

**顺带做出的两处小改进**（都在 P1 自己的代码里）：

- 同哈希内容重复上传时，若该版本上已有在途任务，**复用它而不是再排一条**
  （新增 `AI_JOB_ACTIVE_STATUSES` 与 `_active_job`）—— 否则同一份工作会被排两次。
- 新增 `GET /banks/{bank_id}/source-versions`：`PUT` 是整体替换语义，
  没有这个读接口，前端保存绑定时会顺手解绑该题库的其他资料。

**本轮的生产影响：零。** 未改运行中的 db 镜像、未动 `exampracticesystem_pgdata`、
未改 `main` 发布线、未启用任何 AI 开关；`031` 只存在于分支上。
回滚 = `git revert` 本分支提交，不触及数据（`031` 的 `downgrade()` 具备完整对称性）。

---

### 3.12 AC-AI-02 收口：关着开关跑一遍，并修掉两处「开关形同虚设」

**做了什么**

1. 新增 `scripts/ai_switch_off_smoke.sh`：在**全新空库**上让应用**自己的 lifespan**
   把迁移跑到 head，三个开关全程 `false`，然后断言健康检查、管理员登录与强制改密、
   用户/题库/公告健康等主流程全部可用，且五张 AI 表与 `vector` 扩展在运行结束后仍然存在。
2. 新增迁移 `032_ai_enable_pgvector_extension.py`：`CREATE EXTENSION IF NOT EXISTS vector`；
   **`downgrade()` 有意留空**（§14.2：回滚不删 extension）。
3. 新增 `app/core/features.py`：把 `AI_SOURCE_ENABLED` 接到资料库路由的
   **router 级 `dependencies`** 上，关掉即整块接口 503 + `FEATURE_DISABLED`。
4. 前端页面识别 `503 / FEATURE_DISABLED`，切换成一条说明而不是报错弹窗，并停掉轮询
   （否则每 2.5 秒再撞一次，日志里刷满同一条 503）。

**为什么这轮才发现两处真问题**（都不是测试写法问题，是口径没落地）：

| 问题 | 事实 | 后果 |
|---|---|---|
| 扩展**无人负责创建** | `031` 不含 `create extension`；compose、entrypoint、任何部署脚本里也没有；只有 `ai_p0_pgvector_precheck.sh` 与 `ai_migration_drill.sh` 在**验证流程**里手工建 | §14.2 把扩展的创建者**指派给迁移**（「新增表、**扩展**和索引」），而 AC-AI-02 的前提正是扩展在位。此前演练里那句「预装扩展」把这个缺口**遮住了**：手工建过之后，「迁移到底建不建扩展」就永远测不到。P2 的向量列与 hnsw 索引会直接撞上它 |
| 三个开关**零处读取** | `config.py` 有字段、compose 与 `.env.example` 有口径，但 `backend/app` 全树**没有任何一处读它们**，且 `source_documents.router` 是无条件注册的 | §14.2 说「应用回滚通过关闭三个功能开关完成」，实际关掉开关什么也没关：资料库接口照常可上传、可抽取。AC-AI-02 的**字面**仍成立，但机制是空的 |

**实测到什么**

| 验证项 | 命令 | 结果 |
|---|---|---|
| 关开关跑应用 | `bash scripts/ai_switch_off_smoke.sh` | **SMOKE PASSED** —— 空库 `NONE` → `032`，`vector 0.8.6` 由迁移建出，五张表俱在，public 表 0 → 24；登录/改密/用户/题库/公告健康全 200；5 条 AI 路径全部 **503 + `FEATURE_DISABLED`**；`openapi.json` 仍列出 8 条 AI 路径（功能面在、被闸门拦着） |
| 迁移演练（含 032 的空操作降级） | `bash scripts/ai_migration_drill.sh` | **DRILL PASSED**：head `032`，判据 a/b/c/d 全通过；其中判据 b 实测的正是「032 的空操作 downgrade 没有把扩展带走」 |
| 契约测试 | `pytest tests/ai/test_source_documents_api.py` | **39 passed**（含新增 `FeatureGateTests`，以及"每条路由都挂了闸门"的逐条断言） |

**测得的一个顺序事实**：router 级 `dependencies` 排在路由级依赖之前，所以**未认证**请求也会
先撞闸门拿到 503，而不是先被鉴权拒成 401。这**不泄露任何数据**（该功能存在与否在 §19 里是公开的），
但它是个反直觉的行为，已写进 `features.py` 的文档串，免得下一个人靠猜。

**本轮的生产影响仍然是零。** 未把 pgvector 镜像接线到 compose、未动 `exampracticesystem_pgdata`、
未改 `main`、未启用任何开关。⚠️ 但 `032` 引入了一条**发布顺序约束**：它要求底座已带 pgvector 制品，
所以「换镜像」与「跑 AI 迁移」必须同批发布，且**先换镜像、后跑迁移**；在此之前 `032`
只应出现在隔离测试库与未来的候选环境上。

### 3.13 P2 实现：embedding 表、服务层与混合检索（2026-09-23）

**做了什么**：迁移 `033` 建出 §5.5 的 `embedding_profiles` 与 `chunk_embeddings`
（`halfvec(2560)` + 余弦 HNSW）；模型层 `app/models/embedding.py`；服务层
`ai_embedding.py`（llama.cpp 客户端，stdlib `urllib`，无新依赖）、`ai_search.py`
（keyword / semantic / hybrid + RRF + 快照交集 + degraded 语义）、`ai_indexing.py`
（profile 生命周期、向量写入、重建与原子切换）；§14.1 的六个 `EMBEDDING_*` 配置项
完成三处同步。

**关键实测（为何必须是 halfvec）**：`vector(2560)` **建不出 HNSW**
（`column cannot have more than 2000 dimensions for hnsw index`）；`vector(2000)` 可以；
`halfvec(2560)` + `halfvec_cosine_ops` 可以。§5.5 选 `halfvec` 不是偏好，是硬约束。
半精度往返实测最大误差 `1.208e-04`（`0.333333 → 0.33325195`）。

**实测到什么**

| 验证项 | 命令 / 方式 | 结果 |
|---|---|---|
| 迁移 033 真库演练 | `bash scripts/ai_migration_drill.sh` | **DRILL PASSED**：head `033`，public 表 24 → 26，判据 a/b/c/d 全过；`033 → 032 → 033` 往返干净，downgrade 不动 `vector` 扩展 |
| halfvec 往返与索引 | 隔离库探针（归档 `migration-033-live.log`、`orm-halfvec-roundtrip.log`） | 2560 维写入/读回往返成功；错长度被拒；第二个 active profile 被部分唯一索引拒绝；`enable_seqscan=off` 下 planner 选中 `ix_chunk_embeddings_hnsw` |
| embedding 客户端 | `pytest tests/ai/test_ai_embedding.py` | **26 passed** —— 真 `ThreadingHTTPServer` 假服务：成功/500/400/坏 JSON/缺 data/数量不符/非有限值/维度不符/半开连接；重试只给可重试错误，4xx 不重试；并发上限被服务端观测 |
| 检索服务（SQLite 车道） | `pytest tests/ai/test_ai_search.py` | **36 passed + 6 subtests** —— 词项化、like 转义、摘录、RRF、快照交集、降级不对称（keyword 容忍 stale，hybrid/semantic 抛错）、`embedding_ms`/`search_ms` 分开记 |
| 索引服务（SQLite 车道） | `pytest tests/ai/test_ai_indexing.py` | **21 passed** —— 先探针后写、探针失败零写入、幂等、批量中断后续跑、重建不动版本状态 |
| 检索 + schema（真库车道） | 隔离库 reset → head → `pytest tests/ai/test_ai_search_live.py`（`AI_TEST_DATABASE_URL` 注入） | **19 passed + 9 subtests** —— `udt_name=halfvec`、HNSW indexdef、余弦排序（单位向量解析可验）、跨库隔离、快照交集作用于向量腿、hybrid 融合、降级、planner 走 HNSW、round-trip + 原子切换 |
| 全量 pytest | 默认 / 注入 | **470 passed / 59 skipped / 123 subtests**；注入 `AI_TEST_DATABASE_URL` 后 **506 passed / 23 skipped / 140 subtests**（59 个 skip 里的 19 项 live 用例全部转绿） |
| unittest | `unittest discover` | **Ran 525 — OK (skipped=57)** |
| ruff / compileall | `ruff check app tests ../scripts`、`compileall app tests` | 全绿（修掉一处未使用导入后） |
| 前端 | `vue-tsc -b --noEmit` / `vitest run` / `vite build` | rc 0 / **89 passed** / 构建成功（前端零改动，L3 要求 L1 一并过） |

**施工中踩到的三个坑（已修，留痕防再踩）**：

1. `BankSourceVersion` 与它引用的 `SourceDocumentVersion` 之间**没有 ORM relationship**，
   同一批 flush 单元OfWork 排不出拓扑序，真库上必然撞
   `fk_bank_source_versions_source_version_id` —— 版本行必须先 `flush()` 再绑题库；
   `SourceChunk` 对版本行同理。SQLite 车道测不出这个（外键默认关），
   **只有真库车道能暴露它**。
2. `.op("<=>")` 不传 `return_type=Float()` 时，SQLAlchemy 会拿列类型（`HalfVector`）
   去反序列化标量距离，炸出一个莫名其妙的 `TypeError`；模型层现在会报**人话**错误。
3. `ai_jobs` 只认 `UploadValidationError` 一种编码错误，其余一律变 `AI_JOB_UNEXPECTED`
   —— 服务层先把 `EmbeddingDimensionError` 翻译成 `EMBEDDING_DIMENSION_MISMATCH`
   再抛，否则维度不符会被吞成"意外错误"。

**AC-AI-09～14 的判定口径（⚠️ 不得上调）**：服务层实现与自动化测试均已就绪，
但 **AC-AI-09 不可判通过** —— llama.cpp 服务的 base URL 与**实测**维度仍缺（§9.3），
探针从未对过真实服务；**AC-AI-14** 的容量基线（10,000 资料 / ≥100,000 chunks、
P95 < 500ms）也未执行。在拿到外部输入并实测之前，§19 表格不得把这两项标成通过。

### 3.14 P3 实现：MCP 令牌、`/mcp` 只读端点与审计（2026-09-23）

**做了什么**：迁移 `034` 建 §5.9 的 `mcp_access_tokens`（只存 SHA-256 哈希）与
`mcp_audit_events`（字段即白名单）；`/mcp` 端点（手写最小 JSON-RPC Streamable HTTP，
零新依赖）；四个只读工具 service（`ai_mcp_tools.py`，复用 P2 的 `ai_search` 与五态判定）；
令牌 service（`ai_mcp_tokens.py`）；令牌管理 REST 与前端「MCP 访问」页；
`MCP_ENABLED` 接闸门（503 + `FEATURE_DISABLED`）。

**关键决策：为什么手写 JSON-RPC 而不引官方 `mcp` SDK**
§10.1 只要求 Streamable HTTP + 挂 FastAPI + 业务下沉 service。P3 的工具面是四个只读工具、
无 SSE 推送、无会话状态 —— 恰好是「无状态 JSON 应答」这一档最薄的切片。
仓库一贯零新增依赖（P2 的 embedding 客户端用 stdlib urllib）；SDK 换来的 SSE/OAuth/会话
在局域网第一阶段一样用不上，而 **AC-AI-17 的工具白名单用 schema 表 + dict 分发就能
逐条测试**，SDK 反而把「到底暴露了什么」藏进注册器。协议覆盖 `initialize` /
`notifications/initialized` / `ping` / `tools/list` / `tools/call`，
响应一律 `application/json`（规范允许），不维护 `Mcp-Session-Id`。

**实测到什么**

| 验证项 | 命令 / 方式 | 结果 |
|---|---|---|
| 迁移 034 真库演练 | `bash scripts/ai_migration_drill.sh` | **DRILL PASSED**：head `034`，public 表 26 → 28，判据 a/b/c/d 全过 |
| 关闸烟测 | `bash scripts/ai_switch_off_smoke.sh` | **SMOKE PASSED**：空库 → `034` 由应用自身 lifespan 完成，判据甲乙全过 |
| 令牌 service | `pytest tests/ai/test_ai_mcp_tokens.py` | 生成形状（256 bit / mcp_ 标签 / SHA-256）、四种拒绝 reason（AC-AI-15）、撤销幂等、审计参数白名单与截断（AC-AI-19 形状） |
| 工具 service | `pytest tests/ai/test_ai_mcp_tools.py` | 重名 `ambiguous`（AC-AI-16）、五态上下文与能力矩阵、`unavailable` 非空结果冒充（§8.3）、≤20 条与越界不泄露存在性（AC-AI-18）、白名单无写工具（AC-AI-17） |
| 协议与端点 | `pytest tests/ai/test_mcp_endpoint.py` | 分类/分发全分支、鉴权失败审计、错误响应**不回显令牌任何部分**、tools/list 恰好四工具、路由挂闸门（含 `MCP_ENABLED=false` → 503 的直接断言） |
| 真库车道 | reset → head → `pytest tests/ai/test_ai_mcp_live.py` | **12 passed + 10 subtests** —— 034 的表/约束/唯一索引、重复哈希被拒、**审计事件 `ON DELETE SET NULL` 在真库实测**（删令牌行后事件幸存且前缀保留）、令牌全链路、工具真库数据路径 |
| 全量 pytest | 默认 / 注入 | **528 passed / 71 skipped / 144 subtests**；注入后 **576 passed / 23 skipped / 171 subtests** |
| unittest | `unittest discover` | **Ran 594 — OK (skipped=69)** |
| ruff / compileall | 同 P2 口径 | 全绿 |
| 前端 | `vue-tsc -b --noEmit` / `vitest run` / `vite build` | rc 0 / **89 passed** / 构建成功 |

**施工中踩到的坑（留痕防再踩）**：

1. ⚠️ **SQLite 车道 `DateTime(timezone=True)` 读回 naive datetime** —— 与 aware 的
   `datetime.now(timezone.utc)` 比较直接 `TypeError`。在模型比较入口统一按 UTC 归一化
   （`_aware` helper），两条车道行为一致。这在 P2 的 live 车道没撞上是因为那边的表
   没有要做时间比较的列。
2. ⚠️ **FastAPI `include_router` 的 `_IncludedRouter` 包裹**（P1 就踩过）——
   `app.routes` 不是平铺的，真实 `APIRoute` 在 `original_router.routes` 里且要递归；
   嵌套路由的 `path` 是**模块相对路径**，`/api/v1` 前缀只在顶层应用。
   结构断言按这个已知形状写。
3. ⚠️ **真库 seed 的 FK 拓扑序又中招一次**：`questions` 按表名排序在
   `question_banks` 之前 —— P2 教训的直接复现，逐层 `flush()` 解决。
   另：live 测试的 `_clean()` 必须**覆盖测试自己造的每一行**（本轮 9102 题库
   首跑残留，第二轮全量注入车道撞主键），否则测试在重复执行时自相矛盾。

**AC 口径**：AC-AI-15～19 有自动化测试（SQLite + 真库双车道）；**AC-AI-20 在 P3
落实为机制面**（无写路径 + 工具白名单 + 审计不含正文 —— 注入文本没有可扩大的
scope），完整判定含 proposal 审核交互，属 P4。经 Nginx + 内部 CA 的 HTTPS 暴露属
**部署侧**，compose 未接线前只存在于测试环境。

---

### 3.15 近轮改动评估审计（2026-09-23）

对 P0～P3 相关代码与运行配置做静态复核，审查范围、8 项发现、AC 映射和整改顺序见
[AiFoundationAuditReport.md](AiFoundationAuditReport.md)。本轮未运行测试/迁移/容器，也未连接业务数据库。
未解决项登记于 [FutureImprovements.md](FutureImprovements.md) Q51～Q58，生产开关继续保持 false。

---

### 3.16 审计整改落地与实测（2026-09-23，Q51～Q58）

§3.15 的 8 项发现**已全部在代码侧关闭**。分支 Alembic head 由 `034` 前进到 **`035`**
（新增 `ai_jobs.warnings`，JSON 列）。逐条结论与判据见
[FutureImprovements.md](FutureImprovements.md) Q51～Q58 各条目的「状态」段。

**门禁（WSL 侧；默认车道**不**注入隔离库）**

| 项 | 结果 |
|---|---|
| pytest（默认） | **566 passed / 79 skipped / 148 subtests** |
| unittest（discover） | **Ran 641 — OK (skipped=77)** |
| ruff（`app tests ../scripts`） | All checks passed |
| compileall | OK |
| 前端 | vue-tsc rc 0；Vitest **89 passed**；`vite build` 成功 |
| pytest（注入隔离库） | **378 passed / 83 subtests**（P2/P3 既有真库用例 + 本轮新增 8 项） |

与上一版基线（`528 / 71 / 144`、`594 OK (69 skipped)`）的差值全部来自本轮新增用例；
**skip 数 +8 恰好等于新增的真库车道用例数**。

**三个可重放脚本在新 head 上的实测**

- `bash scripts/ai_migration_drill.sh` → **DRILL PASSED**：空库 `upgrade head` → `035`、
  `035 → 034 → 035` 往返、判据 a/b/c/d 全过、`vector 0.8.6` 与哨兵数据无损、public 表 **28**。
- `bash scripts/ai_switch_off_smoke.sh` → **SMOKE PASSED**：三个开关全 `false`，
  由应用**自身 lifespan** 把空库从 `NONE` 拉到 `035`，`vector` 由 `NONE` 变 `0.8.6` 并保留，
  五张 AI 表在、登录/改密/用户/题库/公告健康全部 200，5 条 AI 路径 503 + `FEATURE_DISABLED`；
  本轮新加的**原件卷断言**通过（判据甲、乙均通过）。⇒ `035` 不只被 alembic 直接验过，
  也被应用的启动路径验过。
- `bash scripts/ai_compose_assert.sh` → **COMPOSE ASSERT PASSED**：backend 与 worker
  两处挂载都指向 `SOURCE_STORAGE_ROOT`、卷类型合法、顶层已声明、**都与 db 的 `pgdata` 分开**，
  且存在 `app.ai_worker` 消费者。

**反向自测（证明守卫真的会咬，而不是恰好没报错）**

- 原件卷断言：① 删掉挂载 → 失败；② 把卷换成 `pgdata` → 失败；
  ③ 挂载目标与 `SOURCE_STORAGE_ROOT` 不一致 → 失败。三条恢复后重新通过。
- 行锁：摘掉 `lock_document_row` 并让两个事务读到同一个 `MAX(version_number)` →
  必然有一个撞唯一约束并被翻译成带码错误（真库车道用例）。

**本轮踩到并记录的坑（都是"看起来已经做了"的假象）**

1. **`docker compose config` 不渲染 profile 门控的服务**：不加 `--profile ai-worker`，
   守卫里"每个声明了 `SOURCE_STORAGE_ROOT` 的服务都要有挂载"这条判断会**静默变成空操作**
   （服务根本不在渲染结果里）。守卫必须断言**渲染后的生效配置**，且要知道渲染口径。
2. **`patch.object(module, "SessionLocal", …)` 换不掉默认参数**：
   `session_factory=SessionLocal` 写成默认值会在**定义时**求值，测试只能真的去连 PostgreSQL。
   改成默认 `None`、调用时回落才可替换。
3. **真库车道的清理必须记账式**：原件是**内容寻址**的，同一个字节序列全库只能有一个版本行。
   用"id 下界"这种粗粒度清理，漏掉一行会让下一次跑到同一份内容时撞上
   `SOURCE_CONTENT_ALREADY_EXISTS` —— 失败信息指向 Q54 的功能，实际是测试自己没扫干净。
4. **覆盖判定必须在热路径上够便宜**：`bank_source_state()` 在一次检索里被调用两次
   （算范围 + 填结果），逐块比条数只能是一条带索引的 GROUP BY；
   `text_hash` 新鲜度放到启用这个冷路径（`activate_profile()`）上把关。
   这处**刻意的不对称**写在两个函数的文档串里，避免后人"顺手统一"把 P95 拖垮。
5. **同一个语义要两条用例才立得住**：`SELECT … FOR UPDATE` 的效果只能在真库验，
   于是拆成"行锁生效 → 拿到 1、2"与"锁被摘掉 → 兜底翻译成带码错误"两条，
   各自有说服力，也不会互相掩盖。

**未关闭（明确不在本轮范围）**：经 Nginx + 内部 CA 的 HTTPS 暴露（部署侧，compose 未接线）、
真实 Embedding 服务实测（⇒ **AC-AI-09 因此不判通过**）、容量基线（AC-AI-14）、
P4 审计运行工具与 run 快照收窄（AC-AI-20）、把 `epcs-postgres-pgvector:16-alpine-0.8.6`
接线到 compose（属发布变更，须与 AI 迁移同批、在 R11-S3 之后）。**生产三个开关保持 `false`。**

### 3.17 第二轮审计（2026-09-24，整改提交 `36bb039`）

第二轮静态审计报告：[AiFoundationReauditReport.md](AiFoundationReauditReport.md)。
Q51～Q58 的指定整改在代码中可见；新发现 Q59～Q64 已登记于
[FutureImprovements.md](FutureImprovements.md)。重点是失联任务缺领取归属隔离、
同版本可并行排处理任务、跨资料并发查重留下空资料、MCP 鉴权早退与畸形参数漏审计，
以及 AC-AI-05 的无文本资料判据未同步。当前不把 AC-AI-05/07/08/15/19 视为完整并发或协议验收通过。

本轮未重跑测试、容器或真库；`36bb039` 提交记录的绿灯是既有证据，
不代表本轮复验。三个 AI 开关继续保持 false。

### 3.18 第二轮审计整改落地（2026-09-24，Q59～Q64）

按复审报告 §5 的顺序修复，与迁移 `036`（`ai_jobs.claim_token` 列 + 冲突组部分
唯一索引 `uq_ai_jobs_active_extract` / `uq_ai_jobs_active_index`）同一提交：

- **Q59 租约**：`claim_next()` 每次领取发不可复用 `claim_token`；`heartbeat` /
  `record_progress` / `finish` 全部按 token 条件更新 —— 任务被回收重领后，旧
  worker 恢复也**更新 0 行**（续不了租、写不进进度、落不了终态）；`execute_claimed`
  在任何事务工作**之前**捕获 token（异常路径上 ORM 已过期，重新读库会读到对手
  的 token，等于把锁钥匙交给对手）。
- **Q60 在途互斥**：`enqueue_exclusive()`（`lock_version_row()` 行锁 + 复用既有
  在途任务 + `IntegrityError` 翻成复用）+ 部分唯一索引在数据库层兜底；process/
  reindex/上传入队与 worker 排索引统一改道。互斥范围按**冲突组**划分
  （`AI_JOB_CONFLICT_GROUPS`）：`{extract, reindex}` 同组互斥 —— 都重写版本
  chunk 与状态；`index` 单独一组 —— 只写向量，且 worker 的「抽取成功 → 排索引」
  衔接发生在 extract 仍 `running` 的时候，一刀切互斥会把衔接挡死（首版实现
  真踩到了，索引自阻塞导致抽取后永远没有向量）。「同组至多一条在途」由此成为
  状态机的一部分，而不是调用方的自觉。
- **Q61 同事务**：`create_document_with_version()` —— document 与首个版本一起
  提交，唯一冲突整体回滚；并发新建（真库 5 轮）与落盘失败都实测零孤儿。
- **Q62/Q63 MCP 入口**：鉴权提前到协议分类之前（无令牌的通知 / 非法 JSON /
  非法 JSON-RPC → 401 + 匿名 `denied` 审计，AC-AI-15 的旁路封死）；`params`/
  `name`/`arguments` 形状校验（`-32602`/`-32601`）+ 工具层 `_int_arg()` +
  `_call_tool` 兜底（`INTERNAL_ERROR` + `error` 审计）—— 未审计 500 清零。
- **Q64 判据修订**：AC-AI-05 拆成「上传期 413/422 且不落行」与「处理期无文本由
  worker 落带码失败」两条（`AiMcpIntegration.md` §16.2、§4 AC 表同步）。

复验用例分布：SQLite 车道 `ClaimLeaseTests`、`PayloadEntryTests`、入队复用与
落盘失败零残留；真库车道 `test_reclaimed_job_rejects_the_previous_claimants_writes`
（双连接租约失效）、`test_concurrent_exclusive_enqueue_produces_a_single_active_job`
（双连接并发入队，恰好一新一复用）、`AtomicDocumentCreationTests`（5 轮并发新建，
恰好一个赢家、零孤儿）。

门禁（2026-09-24，日志归档 `~/acceptance-archive/exam-system/2026-09-24-ai-reaudit-fix/`）：

| 车道 | 结果 |
|---|---|
| pytest 默认 | **583 passed / 84 skipped / 152 subtests** |
| pytest tests/ai 注入隔离库 | **400 passed / 92 subtests** |
| unittest discover | **Ran 663 — OK (skipped=82)** |
| 迁移演练 `ai_migration_drill.sh` | **DRILL PASSED**：head `036`，空库 upgrade / `036 → 035` downgrade / 再 upgrade，判据 a/b/c/d 全过 |
| 迁移车道 `test_postgres_migration_lanes.py` | **4 passed**（`014 → head` 与 `023 → head`，含 036） |
| ruff（门禁口径）+ compileall | 全绿 |
| 前端 vue-tsc / Vitest / build | rc 0 / **89 passed** / 成功 |

### 3.19 第三轮静态审计（2026-09-24，`c359979`）

对 Q59～Q64 整改提交的复核见 [AiFoundationThirdAuditReport.md](AiFoundationThirdAuditReport.md)。
任务行租约、抽取同组互斥、原子建档、MCP 鉴权前移和 AC-AI-05 文档修订均有实现；
新发现 Q65～Q69，已登记于 [FutureImprovements.md](FutureImprovements.md)：业务写入未受租约约束、
index/reindex 跨组并发、并发新建资料的 HTTP 异常未转换、匿名 method 写入审计，
以及 SQL 异常后同会话审计可能失败。AC-AI-07/08 与 MCP 审计的完整验收需按新报告复核。§4 中相关 AC 的历史“✅”
仅反映当时已运行的用例，本节是对其尚未覆盖边界的最新审计判定。

本轮未重跑测试、迁移或容器，提交中记录的绿色结果属于历史施工证据。

### 3.20 第三轮审计整改落地（2026-09-24，Q65～Q69）

按 [AiFoundationThirdAuditReport.md](AiFoundationThirdAuditReport.md) §5 的顺序处理，五项整改如下：

1. **Q65 业务写入纳入租约**（TA-AI-01）：新 `ai_jobs.assert_leased()`（同事务核验 `claim_token` + `running`）与
   `LeaseLostError`；`process_extract()` 四处、`process_index()` 四处（含 `index_chunks` 新增 `lease_check`
   **逐批**回调）业务事务边界前核验，失租即中止；`execute_claimed()` 捕获后回滚并不收尾。任务体入口快照
   token（identity-map：回滚后 ORM 重读会拿到新认领方的 token）。
2. **Q66 冲突模型改为「复用/冲突」两类关系**（TA-AI-02）：抽取族 `{extract, reindex}` 互为同义请求（在途复用，
   同 Q60）；`index` 与抽取族互为**硬冲突**——`conflicting_types()` + `enqueue_exclusive()` 抛新异常
   `AiJobConflictError`，API 翻译为结构化 409 `AI_JOB_CONFLICT`。复用对 index↔reindex 是张冠李戴，
   显式拒绝是唯一正确答案。**交接豁免**：`enqueue_exclusive()` 新增 `ignore_job_ids`，排 index 的抽取任务
   自己还在 running、是前置不是对手（业务写入已全部提交），必须从冲突检查排除——Q60 首版「一刀切互斥
   自阻塞」的镜像坑。**执行层忙碌守卫**：`process_index()` 开跑时同版本有在途抽取族任务且版本状态 ≠
   `ready` → `AI_JOB_VERSION_BUSY` 带码重试让位（入队层之后的第一道执行串行化；交接窗口内版本恰为
   ready，不受影响）。数据库无新迁移：跨型冲突在应用层拒绝（管理路径持版本行锁）+ 执行层守卫串行化。
3. **Q67 上传竞争失败转结构化 422**（TA-AI-03）：`upload_source_document()` 第二段 `try` 补捕
   `UploadValidationError` → `upload_http_exception()`；输家拿到 422 `SOURCE_CONTENT_ALREADY_EXISTS`
   （含归属上下文），不再 500。
4. **Q68 匿名审计白名单化**（TA-AI-04）：`_best_effort_method()` 只放行四个协议方法名
   （initialize/ping/tools/list/tools/call），其余一律 `(unparsed)`——截断存储不是匿名化。
5. **Q69 aborted 事务审计兜底**（TA-AI-05）：工具兜底路径先 `db.rollback()` 再审计；`record_audit()` /
   `touch_last_used()` 加保护，审计不可落库时记「不可审计」运维日志并回滚，结构化结果照常返回。

**门禁（WSL 侧；默认车道**不**注入隔离库）**

| 项 | 结果 |
|---|---|
| pytest（默认） | **664 passed / 23 skipped / 189 subtests** |
| pytest tests/ai（注入隔离库） | **420 passed / 0 skipped / 92 subtests**（含全部真库用例） |
| unittest（discover） | **Ran 683 — OK (skipped=21)** |
| ruff（`app tests ../scripts`）+ compileall | 全绿 |
| `ai_migration_drill.sh` | **DRILL PASSED**（head `036`，判据 a/b/c/d 全过） |
| 迁移车道（`014→head`、`023→head`） | **4 passed** |
| 前端 vue-tsc / Vitest / build | rc 0 / **89 passed** / 成功 |

与上一版基线（`583 / 84 / 152`、注入 `400 / 92`、`663 OK (82 skipped)`）的差值全部来自本轮新增用例；
注：隔离库卷上残留的旧索引 `uq_ai_jobs_active_target`（Q60 首版一刀切设计的产物，卷未随迁移修订重置）
在重置后消失——本轮真库证据全部取自重置后的干净卷。门禁日志归档
`~/acceptance-archive/exam-system/2026-09-24-ai-third-audit-fix/`。

### 3.21 第四轮静态审计（2026-09-24，`79c3222`）

复核 Q65～Q69 的整改提交后，[第四轮审计报告](AiFoundationFourthAuditReport.md) 发现 Q70～Q71：普通 `SELECT` 租约检查与业务 `commit` 间仍能发生重新领取（索引失败路径还会在核验后 `rollback()`）；抽取与索引合法交接的双在途窗口里，`reindex` 被优先复用为旧抽取任务，绕过约定的跨型 409。两项已登记于 [FutureImprovements.md](FutureImprovements.md)。Q67～Q69 的指定路径本轮未见新缺口。

本轮只做静态复核，未重跑测试、迁移或容器，未连接数据库/模型。§3.20 的绿色门禁数字是整改施工记录，不能替代 Q70 的核验后接管和 Q71 的双在途窗口复验。因此 AC-AI-08 的历史“✅”限定于已跑场景，完整业务一致性验收暂缓；生产 AI 开关继续保持 `false`。

### 3.22 Q70/Q71 整改落地（2026-09-24）

**Q70（租约核验不锁行）**：`assert_leased()` 新增 `lock=True` 变体（`SELECT … FOR UPDATE`，token + running 谓词不变），行锁持有到本事务提交；`claim_next()` 的 `FOR UPDATE SKIP LOCKED` 在此期间必然跳过该行，「核验通过后、提交前被接管」从根上消除。接入：`process_extract()` 四个业务事务边界全部持锁；`process_index()` 批前 `lease_check`（普通 SELECT 早停）+ 嵌入之后、每批 upsert 之前 `lease_lock`（锁不能提前到嵌入调用前，否则会挡住心跳线程对同一行的 UPDATE）；置 indexing/ready 前持锁。失败落账：`_mark_failed()` 移除内部 `rollback()`，调用方先回滚失败事务、再新事务持锁核验后才写失败状态。SQLite 忽略 `FOR UPDATE`，锁变体退化为普通检查（单写者串行化下语义成立）。

**Q71（交接窗口 reindex 被错误复用）**：`_resolve_existing()` 查询顺序对调 —— 先查硬冲突（抛 `AiJobConflictError` → 409 `AI_JOB_CONFLICT`，带 `conflicting_job_type`/`conflicting_job_id`），再判同族复用；排 index 的抽取任务仍由 `ignore_job_ids` 豁免。

**测试**（8 项新增）：`test_ai_jobs.py::LeaseGuardTests`（2）与 `EnqueueConflictTests::test_reindex_during_the_handoff_window_conflicts_too` 等（SQLite）；`test_source_documents_api.py::ProcessEndpointTests::test_reindex_during_the_handoff_window_is_a_409`（API 契约）；真库 `test_ai_jobs_live.py::test_a_lease_locked_job_cannot_be_reclaimed_until_commit`（双连接**双屏障**：A 持锁 → B 领取必须 None → A 提交后 B 才领得走）、`test_reindex_during_the_handoff_window_conflicts_on_real_db`、`test_source_documents_live.py::test_a_takeover_during_embedding_stops_the_vector_write`。排障记录：真库用例类 setUp 现统一 `DELETE FROM ai_jobs`（`claim_next` 领最老候选，前序用例遗留任务会插队造成假通过/假失败）；屏障用例的第二道屏障消除「A 的提交（微秒级）跑赢 B 建连接（毫秒级）」的竞态 —— 初版无屏障时稳定假失败，与生产代码无关（隔离脚本证实锁机制本身正确）。

### 3.23 第五轮静态复核（2026-09-24，`74cf173`）

[第五轮审计报告](AiFoundationFifthAuditReport.md) 沿 `claim_next → assert_leased(lock=True) → 业务 commit` 和抽取→索引交接的请求链复核 Q70/Q71：抽取各业务事务与索引逐批向量写入的锁范围已接对，索引失败落账先回滚再持锁重验，交接双在途窗口优先返回 index 冲突。本轮未发现新的高置信度代码缺陷；Q70/Q71 维持“代码侧已关闭”的判定。

审计方核对了施工归档的默认/隔离库 pytest、ruff、迁移和前端门禁摘要，与提交记录一致；**本轮未独立重跑**，未连接数据库或模型。AC-AI-08 的完整判定仍需双 worker 全链路故障注入演练，真实 Embedding、容量、内部 HTTPS、pgvector 底座接线及 P4 验收仍按既有前置处理。生产三个 AI 开关保持 `false`。

### 3.24 AC-AI-08 双 worker 全链路故障注入演练（2026-09-24）

新增 `scripts/ai_fullchain_drill.sh` + `scripts/ai_fullchain_drill.py`：在隔离测试库（重置空卷 → `alembic upgrade head`）上启动**真实 worker 进程**（`python -m app.ai_worker` 常驻轮询 + 独立心跳线程，`--worker-id`/`--poll-interval` 注入），embedding 用本地桩 HTTP 服务（`{base_url}/embeddings`，OpenAI 形状，确定性 2560 维）——真实 worker + 真实 HTTP 客户端 + 真实维度契约，只替换模型本身。检索腿由 AC-AI-11 的自动化测试覆盖，不在本演练裁决范围。故障注入与判定（10 项全 PASS，日志归档 `~/acceptance-archive/exam-system/2026-09-24-ai-fullchain-drill/`）：

- **J1 全链路（2 项）**：健康 PDF 经 `create_document_with_version` 入队后由 worker 自动完成 抽取 → 排索引 → 向量落库，版本 `ready` 且 `chunk_embeddings` 数 == chunk 数（`(chunk_id, profile_id)` 唯一约束兜底"恰好一次"）。
- **J2 击杀接管（2 项）**：worker-a 领到任务后 `SIGSTOP` 冻结（心跳随之停摆）→ 心跳拨过期 → worker-b 重领并跑完，冻结任务终态 `succeeded` 且 `locked_by == worker-b`；接管重跑业务行精确（chunks == total_units，无重复写入）。脚本设计了冻结点持 `FOR UPDATE` 行锁时击杀 A 后二次回收的分支；该分支的实际可达性与取证结论见 §3.25。
- **J3 失败隔离（1 项）**：无文本 PDF（Q53 口径，上传期探针放行）由 worker 判定 `SOURCE_TEXT_NOT_FOUND`，重试额度耗尽后终态失败，不拖垮 worker 循环，后续资料照常 ready。
- **J4 心跳监护（2 项）**：桩服务挂起/延迟 embedding 请求把索引拉长到 45s（> 30s 心跳间隔），期间 `heartbeat_at` 实测前进（14:17:50 → 14:18:20），`locked_by` 稳定不被重领；最终成功且向量全覆盖。
- **J5 双 worker 并发（3 项）**：两个 worker 同时启动消费，extract 与 index 各自落到不同 worker（`locked_by` ≥2 人），全部恰好一次成功，版本 ready + 向量全覆盖。

**施工当时判定：AC-AI-08 完整验收通过（代码侧 + 本演练证据；最新复评见 §3.25）。** 演练为租约、重试、忙碌守卫、心跳和 `SKIP LOCKED` 的已走路径提供了真实进程证据；持锁冻结分支未被本次日志证明，见 §3.25。生产三个 AI 开关**仍保持 `false`**：开关启用另有真实 Embedding 实测（AC-AI-09）、容量基线（AC-AI-14）、内部 HTTPS、pgvector 底座接线等前置，见 §9.5。

### 3.25 本轮施工复评（2026-09-24，`d75b9e3`）

§3.24 记录施工当时的判定；复评见 [AiFoundationRoundAssessment.md](AiFoundationRoundAssessment.md)。10 项 PASS 及实际发生的非持锁冻结接管、失败隔离、心跳和双 worker 分担证据保留。新增演练驱动问题 Q72～Q74：Python 直接入口未在连接前校验测试库目标，持行锁冻结时全表拨过期和终态等待会阻断脚本预设的 SIGKILL 恢复分支，判定失败时先删除 worker 日志再汇总失败。成功日志没有覆盖持锁冻结分支。

**最新判定**：AC-AI-03 的既有守卫证据有效，但新增直接入口违反隔离约束，Q72 修复前不能无保留判通过；AC-AI-08 的已测全链路路径通过，完整覆盖判定暂缓至 Q73 的两类冻结路径可重复实测。Q74 影响失败取证质量。此处未发现新的 worker 业务代码缺陷，生产三个 AI 开关继续为 `false`。

### 3.26 Q72～Q74 整改落地（2026-09-24）

**Q72（入口隔离守卫，P0）**：`ai_fullchain_drill.py` 的 `main()` 在创建 engine、启动任何 worker **之前**强制 `validate_target()`（`guard.check_database_target`：回环地址 + 精确测试库名 + 生产库名黑名单），校验不过退出码 3、零连接零写入；临时存储根在 worker 启动前过 `check_storage_root`。`force_stale()` 限定到本轮冻结的**单个 job ID**。app/guard 依赖改为惰性导入，负向用例在默认 SQLite 车道加载驱动模块不触发 Settings、不连库。新增 `tests/ai/test_fullchain_drill_guard.py`（7 项）：缺失 URL/生产库名/局域网主机/错误库名四类拒绝 + 隔离库 URL 通过 + `check(False)`/`check(True)` 记录语义（Q74）。

**Q73（两条确定性冻结演练，P1）**：持锁/非持锁拆成阶段 1a/1b，不依赖 SIGSTOP 时机：**1a 非持锁**——桩服务挂起 embedding 请求，worker 必然停在 embed 调用里（该窗口无行锁），带 `lock_timeout=2s` 的单行拨过期立即成功（反证），worker-b 重领收尾、向量恰好一次；**1b 持锁**——driver 先独立会话 `claim_next` 真实领取并提交（等价冻结 worker 已提交的 claim），再以第二条连接 `FOR UPDATE` 持住该行（等价冻结在 `assert_leased(lock=True)` 窗口），拨过期**实测被锁阻塞 2.0s**（psycopg2 `LockNotAvailable`），释放锁后拨过期成功、worker-b 接管、chunks == total_units。upload→claim 的竞态用 SIGSTOP/SIGCONT 冻结 b 消除。

**Q74（失败留痕，P2）**：`run()` 先汇总全部判定再清理——全 PASS 才 `rmtree`；FAIL/异常保留现场并打印 traceback，worker 日志拷进 `--archive-dir`（wrapper 传入）。排障实战验证：首轮 1b 异常退出时 `/tmp/ai-fullchain-9gg0mw3w` 现场完整可查。

**重跑证据**：整改后演练 **14 项判定全 PASS**（1a 六项 + 1b 三项 + 心跳两项 + 并发三项），ruff 门禁口径全绿，归档 `~/acceptance-archive/exam-system/2026-09-24-ai-fullchain-drill/fullchain-drill.log`。**AC-AI-03 与 AC-AI-08 恢复无保留判定**；生产三个 AI 开关保持 `false`。

### 3.27 MCP 服务 Agent 实测（2026-09-24）

应用户「作为 agent 接入 MCP 实测」的要求，新增 `scripts/mcp_agent_live_test.py`（由子代理执行、主会话监控）：与既有 pytest 车道不同，这次是**真实 HTTP 进程外实测**——harness 以子进程起 `python -m uvicorn app.main:app`（真实应用实例，非进程内 TestClient），同时起本地桩 embedding HTTP 服务，再用 urllib JSON-RPC 客户端（等价外部 Agent 的调用形态）打 `POST /mcp`。数据用隔离测试库上全链路演练产出的真实资料（`演练资料A` ready 版本，8 chunks 带桩向量），MCP 令牌经 `create_token()` 真实签发（`sources:read`，永不过期）。

**判定 T1～T10 共 15 项全 PASS**（报告 `~/acceptance-archive/exam-system/2026-09-24-mcp-agent-live/mcp-agent-live-report.json`）：

| 判定 | 结果 |
|---|---|
| T1 initialize | `protocolVersion=2025-06-18`、`serverInfo=exam-practice-system/p3-read-only` |
| T2 tools/list | 恰好四个只读工具 |
| T3/T4 resolve_bank | 按名称、按 ID 均 `unique` 且指向题库 9101 |
| T5 get_bank_ai_context | 五态 `ready` + 事实类等能力开启 |
| T6a/T6b search_bank_sources | keyword 与 hybrid 均命中 8 条且 `degraded=false`（hybrid 走桩向量真实 HTTP 调用） |
| T7a/T7b read_source_chunks | 范围内返回 2 块；越界 ID 统一 `out_of_scope` 不泄露内容 |
| T8a～T8d 负路径 | 无令牌 401、伪造令牌 401、未知工具 -32601、params 畸形 -32602 |
| T9 闸门 | `MCP_ENABLED=false` 的第二实例 503 + `FEATURE_DISABLED` |
| T10 审计留痕 | `mcp_audit_events` ok=7 / denied=5 |

**边界（不得过度解读）**：① embedding 是桩服务（确定性 2560 维），向量语义质量不在本次裁决范围——AC-AI-09 的真实 llama.cpp 实测仍是独立前置；② 实例只绑 `127.0.0.1`、令牌只存在于隔离库；③ 生产 `MCP_ENABLED` 保持 `false`，经 Nginx/内部 CA 的 HTTPS 暴露属部署侧未做；④ AC-AI-15～19 的判定仍以自动化测试为准，本次为**运行路径补真实 HTTP 证据**，AC-AI-20（P4）不因此判通过。

**实测中修掉的三处 harness bug**（生产代码零改动）：`resolve_bank` 返回键名实为 `bank_id`；`get_bank_ai_context` 状态键实为 `source_status`；给 uvicorn 注入的环境变量漏了 `AI_EMBEDDING_ENABLED=true` 导致语义腿降级。另修一处流程 bug：seed 失败时未置失败标记导致空报告假 PASS。每轮修改后 ruff 门禁口径全绿。

### 3.28 MCP 自由接入实测（外部 Agent 场景，2026-09-24）

§3.27 验证的是**预设判定的客户端**；本节补上**真实使用形态**：由一个独立子代理扮演外部集成方，只拿到端点 URL、Bearer 令牌和一句自然语言任务（题库名 + 「为『F=ma 是牛顿第二定律公式』这一说法准备资料依据」），**不给工具名、不给参数形状、禁止读取项目源码/数据库/docker**，协议与工具全部靠它自己通过端点发现。服务环境由会话 keeper 提供（复用 §3.27 harness 的桩 embedding、seed、uvicorn 管理组件，端口 18931，仅绑 127.0.0.1）。

**子代理 10 次 RPC 全部成功闭环**（trace `agent_trace.jsonl` 逐行留痕）：

1. `initialize`（自报 2024-11-05，服务端协商回 2025-06-18）+ `notifications/initialized`；
2. `tools/list` 自主发现四个只读工具及 inputSchema，**未从任务书获得任何提示**；
3. `resolve_bank`（按名称）→ `unique`、bank_id=9101；
4. `get_bank_ai_context` → `ready` + 能力矩阵五项全 true；
5. `search_bank_sources`：hybrid「牛顿第二定律」命中 8 条（keyword_score 为 null、纯语义召回）；keyword「牛顿第二定律」「F=ma」各 0 条（占位资料无中文字面内容）；
6. `read_source_chunks` 读取命中的 chunk 3/5/7（事后核验**全部属于绑定版本 1，零越界**）；
7. **探索性负路径**：试探不存在的 `factual_audit_probe` → `-32601`，如实记录、未绕过未重试；
8. 产出 `agent_report.md`（80 行，**令牌零泄露**，grep 复核 0 次出现），结论诚实：占位资料不支持「F=ma」表述，建议维护方核实资料内容。

**审计独立对账**：`mcp_audit_events` 落 ok=6（resolve 1 / context 1 / search 3 / read 1）、denied=2（未知工具试探 + ping），与子代理 trace 完全一致——外部调用者「做过什么」在服务端留痕可查（AC-AI-15～19 运行路径的第二次独立取证）。

**两条有价值的真实观察**（不是缺陷，记录给 P4）：① 能力矩阵声明五项纠错能力，但只读面没有执行工具——能力广告与工具暴露的差距正是 P3/P4 边界，P4 的 `start_bank_audit` 等工具落地后此差距闭合；② hybrid 在 keyword 腿 0 命中时退化为纯语义且 `degraded=false`、语义分区分度弱（~0.016–0.025，确定性桩向量所致）——真实 Embedding 实测（AC-AI-09）时需关注语义分区分度与降级语义是否如预期。

**边界**：仍为桩 embedding（不证语义质量）；会话仅本地回环；生产三开关保持 `false`。证据归档 `~/acceptance-archive/exam-system/2026-09-24-mcp-agent-free/`（report + trace + uvicorn 日志）。

### 3.29 P4 开工：审计运行与候选提交（2026-09-24）

用户授权后按 `AiMcpIntegration.md` §15 的 P4 范围施工（AC-AI-21～27）。开工前先钉死三个口径：① **AC-AI-17 收窄口径**——暂存候选工具（`submit_audit_proposals`）可以有，正式题目写入/删除/审批永远没有（§10.3 禁止清单不变，形状测试同步收窄：banned 词去掉 `submit`、增加 `accept/publish` 断言）；② **scope 层级**——`proposals:write ⊃ questions:read ⊃ sources:read`，单 scope 令牌可调用所有层级 ≤ 自己的工具，`sources:read` 钥匙永远提不了候选（AC-AI-20 的机制基础）；③ **run 是快照**——启动时冻结题目 ID 上界、可检索版本列表与五态，AC-AI-26 由此成为机制而非约定。

**改动清单**：

- 迁移 **`037`**（expand-only）：`ai_audit_runs`（含 `uq_ai_audit_runs_resume_key` 幂等键）、`ai_proposal_batches`（`uq (run_id, idempotency_key)`）、`ai_proposal_items`（8 类 kind CHECK、`uq (run_id, agent_idempotency_key)`、状态机 `pending/accepted/rejected/conflict/invalid`）、`ai_proposal_citations`（对 `source_chunks` RESTRICT——被引用的内容块不允许物理删除）。
- `app/services/ai_audit.py`（新）：run 生命周期（start 快照 / 分页 cursor / finish 核对统计）、`base_question_hash`（§5.8 规范化 JSON SHA-256）、§9.1 确定性规则（首尾空白/连续横向空白/标点异常/异常空行/必填空/选项与答案结构/判断题答案，**围栏代码块内一律不报**）、两层同源校验 `_validate_item`、批次/条目双幂等（先查后返 + 唯一索引兜底）、惰性过期（running 7 天无活动 → expired，只读保留）。
- `app/services/ai_mcp_tools.py`：`search_bank_sources` / `read_source_chunks` 按 §10.2 收紧为 **run_id** 输入，可访问范围 = 运行快照版本列表（停用资料只影响**新**运行；快照外的命中/ID 对外统一 `out_of_scope`，不给探测信号）；新增 6 个审计工具委托 `ai_audit`。
- `app/api/mcp.py`：tools/list 扩至 **10 个工具**；`SERVER_INFO` 升为 `p4-audit-staging`；scope 层级检查在 `_call_tool`；run 资源属主校验在 service 层（别人的 run 一律 `RUN_NOT_FOUND`，不给探测信号）；审计 resource_id 对 run 工具记 `run_id`。
- 测试：新增 `tests/ai/test_ai_mcp_audit.py` **26 项**（SQLite 车道：快照不扩大、两层同源、QUESTION_CHANGED、CITATION_OUT_OF_SNAPSHOT、无原文四类 kind 两层拒绝、format/structural/language/suspected 放行、风险标记不可批量接受、批次/条目幂等、服务端统计、惰性过期、属主隔离、规则引擎与基线哈希）；`test_ai_mcp_tools.py` / `test_mcp_endpoint.py` / `test_ai_mcp_live.py` 按 run 契约同步更新（真库车道补真实令牌行——PG 的 FK 在 SQLite 车道暴露不出来）；实测 harness `mcp_agent_live_test.py` 的 T6/T7 改走 run（新增 T5b start_bank_audit 判定）。

**门禁证据**（归档 `~/acceptance-archive/exam-system/2026-09-24-ai-p4-kickoff/`）：默认 pytest **640 passed / 91 skipped / 174 subtests**；注入隔离库 **708 passed / 23 skipped / 211 subtests**；unittest **727 tests OK (89 skipped)**；ruff + compileall 全绿；`DRILL PASSED`（head **`037`**，空库 upgrade / downgrade -1 / 再 upgrade，public 32 表）；迁移车道 **4 passed**（`014 → head`、`023 → head`，含 037）。

**验收边界（不过度声明）**：AC-AI-21～27 的自动化测试双车道全绿，**本台账不自行判「完整通过」**——判定留给下一轮审计复核（沿用 Q51 以来「审计方复核后才收口」的惯例）；P4 不含审核页面（P5）、正式引用（P5）与真实 Agent 验收（P6，AC-AI-34～37）。生产三个 AI 开关保持 `false`。

### 3.30 第七轮审计：P4 运行与候选边界（2026-09-24，`0cf9c1c`）

[第七轮审计报告](AiFoundationSeventhAuditReport.md) 核对迁移 `037`、P4 服务/工具/协议、SQLite 测试、既有真库测试范围及施工归档。Q72～Q74 的指定整改代码与 14 项全链路演练记录相符，维持关闭；两轮 MCP 真实 HTTP/自由接入证据保留。**本轮未独立运行测试或连接数据库。**

P4 新发现 Q75～Q79：`risk_flags` 为 PostgreSQL `json` 却用于 GROUP BY；快照检索先排名后过滤且停用后 search/read 行为冲突；游标可被客户端直接推进，题目 ID 被误计为数量；唯一冲突的 flush 在异常处理之外、混合批次重放丢逐项结果；候选 after 与 before 快照缺服务端有效性校验。`test_ai_mcp_audit.py` 新增 26 项均使用 SQLite；注入隔离库的总体通过数不能代替 PostgreSQL P4 写链覆盖。故 **AC-AI-21～27 仅保留各指定用例成果，完整判定暂缓**；AC-AI-28 的已实现幂等部分也待 Q78 复验。生产三个 AI 开关保持 `false`。

### 3.31 第七轮整改：Q75～Q81 按审计指定顺序落地（2026-09-24）

严格按 [AiFoundationSeventhAuditReport.md](AiFoundationSeventhAuditReport.md) §4 的推进顺序施工：**先 Q75/Q76 → 再 Q77～Q79 → 隔离 PG 真实闭环复验 → Q80/Q81**。判定权仍在审计方，本节只记录改动与证据。

**改动清单**：

- **Q75（`ai_audit._live_counts`）**：去掉对 `json` 列 `risk_flags` 的 `GROUP BY`，改为按行取回 `(kind, risk_flags)` 后服务层计数 —— SQLite 与 PostgreSQL 同一条代码路径。`checked_count` / `explanations_skipped_source_unavailable` 改为真实 COUNT（新增 `_snapshot_question_count`），响应新增 `snapshot_question_count`。
- **Q76（快照检索）**：`ai_search.resolve_scope()` 新增 `snapshot_strict` 语义（快照即范围、候选与排名前生效、不回查实时绑定），`search_bank_sources_tool` 传入 run 快照并删除排序后过滤；响应 `source_status` 固定为运行快照五态。停用后的统一口径：**已启动运行 search/read 都按快照继续可用；停用后新开运行两者都 unavailable**。新增 `top_k=1` 新版本高分不挤占、停用后双工具一致性用例。
- **Q77（游标与统计）**：`get_audit_page` 的 cursor 必须等于服务端单调游标（倒退/跳页 `INVALID_CURSOR`）；`finish_run` 只接受与服务端一致的游标、完整性判定基于计数而非 ID 对比、`partial` 严格布尔校验（`bool("false")` 陷阱消除）。新增未读页 finish / 重读旧页 / 稀疏 ID（跨题库占位更高 ID）/ 非法 partial 用例。
- **Q78（并发幂等）**：批次 flush 纳入 `IntegrityError` 处理（冲突→回滚→整体重放）；条目插入用 **SAVEPOINT**（`begin_nested`）隔离，冲突项改报 duplicate（指向并发赢家的 proposal），批次与条目分别处理；逐项结果持久化到 `ai_proposal_batches.item_results`（**迁移 `038`**，expand-only，`server_default '[]'`），`_batch_result` 重放优先取存档。同键重放检查移到 `RUN_CLOSED` 之前 —— 收尾后的同键重试仍能取回原结果。
- **Q79（候选有效性）**：`after` 白名单 `content/options/answer/explanation/tags` + 类型检查；after 应用到原题副本（`_apply_after`）后复检确定性规则，**新问题 → error（`AFTER_RULE_VIOLATION`）、未修掉的原有问题 → warning（`AFTER_PREEXISTING_ISSUE`）**；`candidate.before` 由服务端构造（含当前基线哈希），客户端伪造值忽略。
- **Q80（文档）**：`docs/DEVELOPMENT.md` 新增 P4 章节（10 工具、`run_id` 快照、服务端游标、head `038`）。
- **Q81（harness 数据范围）**：`mcp_agent_live_test.py` 的 `seed()` 改为 `purge_script_owned()` 定向清理（管理员用户名 + 题库名前缀），每轮创建随机后缀新题库；T2 判定更新为 10 工具面。新增 `tests/ai/test_mcp_agent_live_seed.py`（外部行不变 + 空操作两用例）。
- 测试：`test_ai_mcp_audit.py` 更新/新增至 **40 项**（含 Q76/Q77/Q79 各组负向用例与混合批次重放）；**新增 `tests/ai/test_ai_mcp_audit_live.py` 6 项**（真库闭环）。

**真库闭环复验（隔离 PG，`epcs-ai-test`）**：迁移 `037 → 038` 实跑；`test_ai_mcp_audit_live.py` **6 passed** —— ① 完整请求体路径闭环（start → 分页×2 → search/read → validate 拒空题干 → 混合批次 submit（1 staged + 1 rejected）→ status 计数 → finish → 同键重放逐项一致）；② 未读页 finish 被服务端游标核对拒绝；③ Q75 的 0/1/多标记计数（status + finish 双核对）；④ 稀疏 ID 计数；⑤ **双连接屏障同批次键并发**（赢家落库、输家 `replayed=true` 且结果逐项一致、库内恰一行）；⑥ **同条目键跨批次并发**（SAVEPOINT 后 duplicate 指向同一 proposal、库内恰一行）。

**门禁证据**（归档 `~/acceptance-archive/exam-system/2026-09-24-ai-seventh-fix/`）：

| 车道 | 结果 |
|---|---|
| `ruff check app tests ../scripts` / `compileall` | **Ruff 报 3 个 F401（本轮审计按原始日志更正）** / compileall rc 0 |
| `pytest`（默认，`DATABASE_URL`=不可达 db:5432） | **655 passed / 97 skipped / 183 subtests** |
| `ai_migration_drill.sh`（自带 reset） | **DRILL PASSED**（head **`038`**，空库 upgrade / downgrade / 再 upgrade） |
| 迁移车道 `test_postgres_migration_lanes.py` | **4 passed**（`014 → head`、`023 → head`，含 038） |
| `pytest`（注入隔离库，真库用例全量） | **729 passed / 23 skipped / 220 subtests**（含 `test_ai_mcp_audit_live.py` 6 项闭环与并发） |
| `unittest discover` | **Ran 748 — OK (95 skipped)** |

**验收边界**：AC 判定权在审计方；本节不自行宣布 AC-AI-21～28 完整通过。生产三个 AI 开关保持 `false`，AI 分支不合回 `main`。

> **更正与修复记录（2026-09-25，Q83）**：上表 Ruff 行由第八轮审计按原始日志更正（实际 3 个 F401：`test_ai_mcp_audit_live.py` 的 `NullPool`/`create_engine`/`require_ai_test_target` 未使用，原始失败日志保留在 `2026-09-24-ai-seventh-fix/gate-ruff-compileall.log` **不覆盖**）。整改：三个导入已删除，在隔离环境重跑原命令 `ruff check app tests ../scripts` 记**独立退出码 rc=0**，新日志归档 `~/acceptance-archive/exam-system/2026-09-25-ai-eighth-fix/gate-ruff.log`（Ruff 与 compileall 分开记录）。详见 §3.33。

### 3.32 第八轮审计：P4 整改复核（2026-09-25，`ad2bf66`）

[第八轮审计报告](AiFoundationEighthAuditReport.md) 复核 Q75～Q81 整改、迁移 `038`、新增真库测试与施工归档。Q75/Q76/Q78/Q79/Q80 的指定路径已有对应实现；隔离 PG 归档为 `6 passed`、总车道 `729 passed / 23 skipped`，迁移演练 `DRILL PASSED`。这些是施工方证据，本轮未独立重跑。

新增 Q82～Q87：响应丢失后单调游标无法恢复页、Ruff 原始日志有 3 个 F401 却被记录全绿、演练清理仍可误删同名管理员令牌且不处理 proposal 外键、候选嵌套结构未校验、状态统计无界物化、题目总数“快照”实时漂移。Q77 只收口任意跳页与 ID 数量混淆，Q81 只收口全表删除；AC-AI-21～28 保留已测路径而**不判整体通过**，AC-AI-36 受 Q82 阻断。生产三个 AI 开关保持 `false`。

### 3.33 第八轮整改：Q82～Q87 按审计指定顺序落地（2026-09-25）

严格按 [AiFoundationEighthAuditReport.md](AiFoundationEighthAuditReport.md) §3 的推进顺序施工：**先 Q82+Q83 → 再 Q84/Q85/Q87 → Q86 归入容量取证**。判定权仍在审计方，本节只记录改动与证据。

**改动清单**：

- **Q82（确认制游标，`ai_audit.get_audit_page` / `finish_run`）**：`ai_audit_runs` 新增 `confirmed_cursor_question_id`（**迁移 `039`**，expand-only，旧行回填为原 `cursor_question_id`）。协议：回传上一页 `next_cursor` = 确认已处理并交付下一页；响应丢失时重传旧游标（= 已确认边界）**幂等重取同一页**（按 `(confirmed, delivered]` 确定性 ID 区间重放，`redelivered=true`，进度不动）；其他值 `INVALID_CURSOR`。`checked_count` 与 finish 完整性基于已确认游标；finish 接受最后交付游标并自动确认，运行完成后同游标重试幂等返回原终态（`replayed=true`）。`/mcp` 两个工具的 schema 描述同步。
- **Q83（门禁证据）**：删 `test_ai_mcp_audit_live.py` 三个未用导入；隔离环境重跑原 ruff 命令记**独立退出码 rc=0**（新日志与 compileall 分开归档，原始失败日志不覆盖）；台账 §3.31 追加更正与修复记录（见上）。
- **Q84（清理属主）**：`purge_script_owned` 令牌清理改「harness 管理员属主 + `mcp_live_` 前缀标记（`TOKEN_OWNER_MARKER`）」双条件 —— 实测令牌由脚本自建（不再走 `ai_mcp_tokens.create_token`），同名管理员的未标记令牌/审计不被误删；候选链 citations → items → batches → runs 按引用依赖**先**于题目/绑定/题库清理（RESTRICT 外键不阻断，旧 run 不残留）。
- **Q85（嵌套结构）**：`_validate_item` 新增 `_after_structure_issues`（`AFTER_FIELD_STRUCTURE_INVALID`）—— `options` 键非空字符串/值为字符串、`tags` 元素为字符串；validate 与 submit 共用。
- **Q86（聚合统计）**：`_live_counts` 在 PostgreSQL 上改单条聚合 SQL（`count(*) FILTER` + `risk_flags::jsonb @>`），不物化候选行；SQLite 车道保留有界流式，返回形状一致。容量基线（大量批次时延/内存）归 AC-AI-14。
- **Q87（冻结分母）**：`start_run` 把快照题目总数冻结进 `ai_audit_runs.snapshot_question_count`（迁移 `039` 同批，旧行确定性回填）；status/finish 新增 `missing_question_count`（消失披露）与 `remaining_question_count`（现存未读），finish 完整性按 remaining 判定 —— 现存未读为 0 即完整，不再静默缩小分母。
- **测试**：`test_ai_mcp_audit.py` 更新/新增（确认制重取、finish 重放、跳页/倒退拒绝、Q87 披露、Q85 嵌套）；`test_ai_mcp_audit_live.py` 新增 3 项真库（Q82 故障注入闭环、Q86 多批次聚合、Q87 删题披露）+ Q83 导入修正；`test_mcp_agent_live_seed.py` 新增候选链清理用例与 **PG 真库类 `PurgeScriptOwnedPostgresTests`**（属主边界/外键链/run 不残留）。
- **文档**：`docs/DEVELOPMENT.md` 新增第八轮章节；`FutureImprovements.md` Q82～Q87 状态更新；`AiMcpIntegration.md` §20 变更记录；本节与 §9.13。

**门禁证据**（归档 `~/acceptance-archive/exam-system/2026-09-25-ai-eighth-fix/`）：

| 车道 | 结果 |
|---|---|
| `ruff check app tests ../scripts`（独立退出码，Q83） | **rc 0**（`gate-ruff.log`） |
| `compileall app tests` | rc 0（`gate-compileall.log`） |
| `pytest`（默认，`DATABASE_URL`=不可达 db:5432） | **661 passed / 101 skipped / 185 subtests** |
| `unittest discover` | **Ran 758 — OK (99 skipped)** |
| `ai_migration_drill.sh`（自带 reset） | **DRILL PASSED**（head **`039`**，空库 upgrade / downgrade / 再 upgrade，`gate-migration-drill.log`） |
| 迁移车道 `test_postgres_migration_lanes.py` | **4 passed**（`014 → head`、`023 → head`，含 039；`gate-migration-lanes.log`） |
| `pytest`（注入隔离库，真库用例全量） | **739 passed / 23 skipped / 222 subtests**（含 P4 真库 9 项：闭环/丢包重取/finish 重放/Q86 聚合/Q87 删题披露/并发幂等×2/风险标记计数/稀疏 ID） |
| 全链路演练 + MCP harness 真实 HTTP 实测 | **DRILL PASSED** + **16 项 PASS**（新 `mcp_live_` 标记令牌过真实鉴权链路、定向清理生效；`harness-fullchain-drill.log` / `harness-mcp-live.log`） |

**验收边界**：AC 判定权在审计方；本节不自行宣布 AC-AI-21～28/36 完整通过。生产三个 AI 开关保持 `false`，AI 分支不合回 `main`。

### 3.34 第九轮审计：确认制游标与 P4 收尾（2026-09-26，`23a4801`）

[第九轮审计报告](AiFoundationNinthAuditReport.md) 静态复核迁移 `039`、Q82～Q87 整改、SQLite/隔离 PG 用例源码、MCP harness 与归档日志。指定路径有对应实现；新 Ruff 归档写 `All checks passed!`，原失败日志未覆盖；施工方隔离 PG 归档 `739 passed / 23 skipped`、迁移演练 `DRILL PASSED`、真实 HTTP harness 16 项 PASS。本轮未独立重跑。

新增 Q88～Q92：completed/expired run 仍可取页改游标；同 run 并发取页无锁、不同 limit 可能让成功响应的 cursor 失效；`AUDIT_INCOMPLETE` 返回前改动游标且可能被 MCP 审计提交；冻结总数未冻结题目成员，低 ID 题可后来移入旧 run；Q82 真库丢包用例直接调同进程 `_handle_payload`，尚非真实 HTTP 断线。**AC-AI-21～28 完整判定暂缓，AC-AI-36 真实 Agent/传输层续跑仍未验收**。生产三个 AI 开关保持 `false`。

**整改（同日，按审计 §3 指定顺序）**：

- **Q88（终态门控）**：`get_audit_page` 开头强制 `run.status == "running"`，completed/expired 取页一律 `RUN_CLOSED`，只读进度走 get_audit_status；SQLite 补部分收尾后取页 + finish 重放稳定、过期后取页两用例。
- **Q89（并发行锁）**：取页游标判定前 `SELECT … FOR UPDATE` + `db.refresh`（SQLite 忽略 FOR UPDATE、退化为顺序执行语义不变）；真库双连接 Barrier 同 cursor 不同 limit → 同一已交付页、其一 `redelivered=true`，回传后按剩余成员推进直至空页。
- **Q90（失败事务）**：`finish_run` 重排为「prospective 只读校验 → 后赋值游标/completed」；MCP 分发层 `except ToolInputError` 补 `db.rollback()`。SQLite `db.expire_all()` 断言 + 真库经 `_handle_payload` 断言错误前后游标/status 不变（错误信封 `error.code=AUDIT_INCOMPLETE`）。
- **Q91（成员快照）**：迁移 `040` 建 `ai_audit_run_questions`（复合 PK、无题目外键、随 run CASCADE；旧行回填），`start_run` 一次性 `INSERT … SELECT` 冻结成员；取页/checked/_live_counts 全改按「成员 ∩ 现存」查询。SQLite 低 ID 移入、移出+移入两用例；真库移出+移入 → missing=1、remaining=1、finish 完整。
- **Q92（真实 HTTP 断线）**：harness 新增 `phase_audit_resume`（T11a～T11f）：`_send_and_drop` 原始 socket 发送后不读响应断开（发送后等待 0.5s 保证服务端读完 body 并提交，否则 uvicorn 撞 ClientDisconnect 工具从未执行）→ 新连接 status 轮询确认点前移 → 旧 cursor 幂等重取 `redelivered=true` → 确认后空页 → finish completed checked=2；证据写入报告 JSON `audit_resume`。harness seed 改双令牌（`sources:read` / `proposals:write`——取页要求 ≥ questions:read，单一令牌被 SCOPE_NOT_ALLOWED 拒绝）。

**门禁归档 `~/acceptance-archive/exam-system/2026-09-26-ai-ninth-fix/`**：ruff/compileall rc0、pytest 默认 **666 passed / 104 skipped / 185 subtests**、注入隔离库 **747 passed / 23 skipped / 222 subtests**（tests/ai 真库 12 项全绿）、unittest **OK (skipped=102)**、迁移演练 **DRILL PASSED（head 040：空库 upgrade / downgrade -1 / 再 upgrade）**、迁移车道 4 passed（`014→head`、`023→head` 含 031/032/039/040）、全链路演练 rc0、MCP harness **22 项 PASS**。判定权在审计方：P4 整体判定与 AC-AI-36 真实 Agent 续跑待复验；Q86 容量基线仍归 AC-AI-14。

### 3.35 第十轮审计：P4 运行事务边界（2026-09-28，`35124c9`）

[第十轮审计报告](AiFoundationTenthAuditReport.md) 静态复核 Q88～Q92 整改、迁移 `040`、并发用例及 T11 真实 HTTP 断线续跑。指定路径有对应实现；施工归档的最终门禁为默认 pytest `666 passed / 104 skipped`、隔离 PG 重跑 `747 passed / 23 skipped`、迁移演练 `DRILL PASSED`，MCP harness 22 项 PASS。首次真库车道两项失败及其修复后重跑均有日志保留。本轮未独立重跑。

新增 Q93～Q95：取页的终态检查在行锁前，收尾并发提交后未重检；候选提交与收尾没有共用 run 事务边界，可在 completed 后落新 pending 候选；启动 run 的 COUNT 与成员 `INSERT … SELECT` 分多次读取，题库并发移库可令冻结总数与成员不一致。AC-AI-21～28 保留已测路径但整体判定暂缓；AC-AI-36 的预设客户端 HTTP 断线有证据，真实 Agent 自主恢复仍未验收。生产 AI 开关继续关闭。

**整改（同日，按审计 §3 指定顺序）**：

- **Q93（取页/收尾互斥）**：新增 `_lock_run`（run 行 `FOR UPDATE` + `db.refresh`）作为取页/收尾/提交共用的串行化原语；`get_audit_page` 改**先锁后判**（锁后重检 running，等锁期间被并发收尾的运行同样 RUN_CLOSED）；`finish_run` 也在 `_own_run` 后先取同一行锁，状态判定与终态写入全部锁后进行（并发双 finish 恰有一个写终态，另一个走重放）。真库用例：时序 A（收尾先持锁并 partial 收尾提交 → 取页锁后重检 `RUN_CLOSED`、游标不变）、时序 B（取页先提交 → 收尾确认整库交付，checked=2）。
- **Q94（提交/收尾互斥）**：`submit_proposals` 在重放检查前取同一 run 行锁：收尾先提交 → 提交侧锁后重检 completed，新键 `RUN_CLOSED` 且零落库（连批次行都不留）；提交先完成 → finish 锁后统计必然包含先落库批次；锁后重放查询可见并发提交者的批次——同键重放在 closed 后仍可用。真库用例：收尾持锁 → 提交 `RUN_CLOSED` 且 `ai_proposal_batches` 无该键；先提交后收尾 `candidate_count=1`；completed 后同键重放 `replayed=true`。
- **Q95（启动快照原子性）**：`start_run` 重构——run 先占位 flush，随后**单条** `INSERT … SELECT` 同时定上界（`id <= (SELECT max(id)…)` 子查询同语句）并冻结成员；`snapshot_question_count`/`max_question_id` 从**实际插入的成员行**派生（count/max）——冻结总数恒等于成员行数，COUNT 与成员间无穿插窗口，进度永不超分母。真库用例：并发移库线程反复移动边界题 93005，6 次 start_run 逐一断言总数==成员行数、上界==成员上界，取页交付 ≤ 分母。
- 无新迁移（head 保持 `040`）；Q92 的 T11 真实 HTTP 断线链在门禁中复跑核对不回退（harness 22 项 PASS）。

**门禁归档 `~/acceptance-archive/exam-system/2026-09-28-ai-tenth-fix/`**：ruff/compileall rc0、pytest 默认、注入隔离库（tests/ai 真库 16 项全绿）、unittest、迁移演练 DRILL PASSED（head 040）、迁移车道 4 passed、全链路演练 rc0、MCP harness 22 项 PASS。判定权在审计方：P4 逐条判定与 AC-AI-36 真实 Agent 续跑待复验；Q86 容量基线仍归 AC-AI-14。

### 3.36 第十一轮审计：锁外惰性过期与并发证据（2026-09-28，`5135c79`）

[第十一轮审计报告](AiFoundationEleventhAuditReport.md) 静态复核 Q93～Q95 整改。正常运行路径的取页/候选提交/收尾已共用 run 行锁，启动总数与上界改从已插入成员行派生；施工归档最终记录默认 pytest **666 passed / 108 skipped**、隔离 PostgreSQL **751 passed / 23 skipped**、迁移演练 DRILL PASSED、MCP harness **22 项 PASS**。本轮未独立重跑。

新增 Q96（P1）：`_own_run` 在行锁前由 `_refresh_run` 基于旧 running/活动时间直接提交 expired，可能覆盖并发完成或新的活动时间；Q97（P2）：新增并发用例未用确定性屏障证明反向获锁顺序与移库交错。AC-AI-21～28 整体判定继续暂缓；AC-AI-36 的预设客户端 HTTP 续跑有归档，真实 Agent 自主恢复未验。生产 AI 开关继续关闭。

**整改（同日，按审计 §3 指定顺序）**：

- **Q96（锁外过期不覆盖并发写入）**：`_refresh_run` 的盲写（`run.status="expired"; db.commit()`）改为**条件 UPDATE**——`WHERE id=:id AND status='running' AND last_activity_at=:读到的值`，提交后 `db.refresh` 按最新状态判断。并发收尾已提交终态、或并发取页/提交刚推进活动时间时 WHERE 不再匹配（rowcount=0）；锁外的这条路径（取页/收尾/提交/status/同键重放全部经由 `_own_run`）从此不可能把并发写入的终态覆盖回 expired，也不会误过期刚恢复活跃的运行。真库用例 `test_stale_expiry_never_overwrites_concurrent_writer_on_postgres` 三分支：① 旧 running 快照 + 并发终态提交 → 过期路径返回 completed、落库仍 completed；② 旧 running 快照 + 并发活动时间提交 → 保持 running；③ 无并发时真过期仍落 expired（功能不回退）。用例注记：finish_run 自身的 `_own_run` 在越限后调用会先行过期——那是另一条正确路径（真过期优先于收尾），不属本竞态，故分支 ①② 的"另一会话"以其提交表示。
- **Q97（并发证据补强）**：① 新增 `_wait_for_blocked_session`——轮询 `pg_stat_activity` 的 `pg_blocking_pids`，确认当前库存在真实阻塞在行锁上的会话，替换原先 `sleep(0.3)` 碰时间；Q93 时序 A、Q94 时序 1 的"后到者"都先被观测到**已读旧状态并阻塞**，主线程才释放先持锁者。② Q93 时序 B 与 Q94 时序 2（"先完成"分支）改为同样的确定性并发构造：持锁方等观测信号再提交，后到者锁后按最新状态行动——Q93 时序 B 用真实客户端重试模式（旧 cursor 收尾锁后得 `AUDIT_INCOMPLETE`，Q90 语义顺带取证，重读后按新 delivered 完整收尾 checked=2）。③ 全部工作线程经 `_run_in_thread` 包装，join 后断言零异常。④ Q95 移库线程记录每次已提交归属变更（`moves` 账目）并断言实际发生过移入/移出、成员 ID 集合 ⊆ 已知题集、从未移动的 93001 恒在成员内。
- 无新迁移（head 保持 `040`）；Q92 的 T11 真实 HTTP 断线链在门禁中复跑核对不回退。

**门禁归档 `~/acceptance-archive/exam-system/2026-09-28-ai-eleventh-fix/`**：ruff/compileall rc0、pytest 默认 **666 passed / 109 skipped / 185 subtests**（新增 Q96 用例在默认车道 skip）、注入隔离库 **752 passed / 23 skipped / 222 subtests**（tests/ai 真库 **17 项全绿**——新增 Q96 用例）、unittest **OK (skipped=107)**、迁移演练 DRILL PASSED（head 040）、迁移车道 4 passed、全链路演练 rc0、MCP harness 22 项 PASS。判定权在审计方：P4 逐条判定与 AC-AI-36 真实 Agent 续跑待复验；Q86 容量基线仍归 AC-AI-14。

### 3.37 第十二轮审计：Q96 收口与 Q97 证据边界（2026-09-29，`c470269`）

[第十二轮审计报告](AiFoundationTwelfthAuditReport.md) 静态复核 Q96～Q97 整改。`_refresh_run` 的条件 UPDATE（当前 status 与读到的活动时间匹配）及提交后刷新收口旧过期判定覆盖并发写入的缺陷；真库三分支用例有施工归档。Q93/Q94 的两种锁竞争顺序由事件与 `pg_blocking_pids` 观测补证。Q95 的移库用例虽记录至少一次提交，但没有证明提交穿插在任一次 run 启动时，也未核对边界题逐次成员归属；Q97 此部分仍待补。阻塞观测也未绑定目标会话 PID。

施工归档记录默认 pytest **666 passed / 109 skipped**、隔离 PostgreSQL **752 passed / 23 skipped**、迁移演练 DRILL PASSED（head `040`）、MCP harness **22 项 PASS**；本轮未独立重跑。未发现新的高置信度业务代码缺陷。P4 已测路径可继续逐条验收，整体判定暂缓；AC-AI-36 真实 Agent 自主恢复、AC-AI-14 容量基线等仍单独取证，生产 AI 开关保持关闭。

**整改（同日，按审计 §2 补证判据）**：

- **锁等待观测绑定身份**：`_wait_for_blocked_session` 升级为返回等待者 PID（超时返回 `None`）并支持两个可选绑定——`expected_blocker_pid`：持锁方连接的 `pg_backend_pid()`（测试里提前记录），等待者的 `pg_blocking_pids` 必须包含之，证明阻塞方/持锁方确实是这一对会话；`blocked_table`：等待者的**未授予锁**必须落在目标表上，证明阻塞点就是预期的临界资源。Q93 时序 A/B 与 Q94 两个分支的**四处调用点**全部改为绑定持锁方 PID（持锁线程先记 PID 再取 `FOR UPDATE`，主线程经事件同步后传入）。
- **启动快照确定性屏障**：新增 `test_start_snapshot_move_commit_barriers_on_postgres`（三场景双连接屏障，替换上一轮 `len(moves)>0` 的时间碰撞取证）：**场景 1（提交在成员插入前）**——屏障会话 `LOCK TABLE ai_audit_runs IN SHARE MODE` 挡住 start_run 首条写语句（run 行 INSERT 需 RowExclusive，与 SHARE 冲突），阻塞方 PID 绑定屏障会话后，移库在该窗口内提交 → 成员精确等于**移库后**完整快照 {93001}，总数/上界逐项相等；**场景 2（提交在成员插入后）**——屏障会话以非成员题 93999 的行锁开启并发事务（独立连接核实 `idle in transaction`，事务横跨 start_run 全程且与成员 FK 无冲突），start_run 完整落库后才提交移库 → 成员保持启动快照 {93001, 93005}，移库不回溯改写成员；**场景 3（提交落在成员插入语句中）**——屏障会话 `LOCK TABLE ai_audit_run_questions IN SHARE MODE` 挡住成员 INSERT…SELECT 本身（`blocked_table` 把等待者的未授予锁绑定在成员表上，证明 run 行已插入、阻塞点即成员插入），移库在该窗口内提交 → 成员集合必为**某一个完整快照**（语句级快照原子性，绝不混杂前后两态），总数/上界从成员行派生逐项相等。三场景工作线程均经 `_run_in_thread` 收集异常，join 后断言零异常且不卡死（`is_alive` 检查）。
- 无新迁移（head 保持 `040`）；原 Q95 持续移库压力用例保留为不变量抽查（docstring 注明确定性取证已由屏障用例承担）。

**门禁归档 `~/acceptance-archive/exam-system/2026-09-29-ai-twelfth-fix/`**：ruff/compileall rc0、pytest 默认 **666 passed / 110 skipped / 185 subtests**（新增屏障用例在默认车道 skip：110 = 109 + 1）、unittest **OK (skipped=108)**、迁移演练 DRILL PASSED（head 040）、迁移车道 4 passed、注入隔离库 **753 passed / 23 skipped / 222 subtests**（tests/ai 真库 **18 项全绿**——新增 Q97 三场景屏障用例）、全链路演练 rc0、MCP harness 22 项 PASS（T11 断线续跑复跑不回退）。判定权在审计方：AC-AI-21～28 逐条签收与 AC-AI-36 真实 Agent 续跑待复验；Q86 容量基线仍归 AC-AI-14。

### 3.38 第十二轮整改验收：Q97 启动快照证据（2026-09-29，`ff1d0aa`）

[第十二轮整改验收报告](AiFoundationTwelfthFixAcceptanceReport.md) 按 §3.37 与第十二轮审计的补证判据独立验收。锁等待观测已绑定持锁方 PID，成员插入场景还核对目标表；双连接屏障分别证明移库提交在成员插入前、后时的精确成员集合与冻结总数/上界。Q97 **本轮整改验收通过**。语句中场景只有一题变动，不能单靠该断言证明多题并发变动绝无混合快照；该语义仍由 PostgreSQL 单语句快照与服务层实现支撑。

验收前用受保护脚本只重置 `epcs-ai-test` 测试卷并迁移到 `040 (head)`；本轮**独立执行** P4 真库文件 **18 passed**、全量后端 **753 passed / 23 skipped / 222 subtests**、Ruff/后端 compileall/前端 type-check 全通过。首次全量运行因应用库与测试库 URL 相同、代理影响 `.invalid` 域名及非空测试数据产生三项失败；修正隔离配置、禁代理并重置专用测试卷后重跑全绿，失败过程及证据限度均保留在验收报告。P4 其他 AC 继续逐条签收；生产 AI 开关保持关闭。

**证据限度收口（同日，施工记录）**：按验收 §3 的建议把场景 3 升级为**双题反向移库**——屏障事务在成员 `INSERT … SELECT` 等待窗口内同一事务提交 93005 移出 BANK、93999（id 更大）移入 BANK（成为新上界），成员集合**精确断言**为 {93001, 93005}（启动快照）与 {93001, 93999}（移库后快照）二者之一，任何混杂形态（如 {93001, 93005, 93999} 或 {93001}）直接失败。「多题并发变动下无混合快照」由此获得独立确定性证据，不再只由 PG 语句快照语义背书。门禁归档 `~/acceptance-archive/exam-system/2026-09-29-ai-twelfth-fix2/` 全绿（各项结果与 §3.37 归档一致）。

### 3.39 P5 审核链 + AC-AI-36 自主恢复演练 + AC-AI-14 容量基线（2026-09-29）

#### P5 审核链（代码侧完成，判定权在审计方）

- **迁移 `041`**：新增正式引用表 `question_source_citations`（`question_id` FK questions **CASCADE**、
  `chunk_id` FK source_chunks **CASCADE**、`source_version_id` 快照值、`ordinal`、`excerpt`、
  `uq_question_source_citations_position (question_id, chunk_id, ordinal)` 唯一 + 两个索引）。
  与暂存引用（RESTRICT）语义相反：正式引用随题/随 chunk 删除，暂存引用反过来挡删除。
- **服务层 `app/services/ai_review.py`**：`list_runs`（pending 计数子查询排序）、`list_proposals`
  （status 筛选 + `_citation_views` chunk 定位/摘录预览）、`get_proposal`（当前值 vs 拟改为 diff +
  `question_current` 与当前 base hash）、`decide_proposal`（accept / accept_edited / reject；
  base hash 不一致 → 单项抛 `QUESTION_CHANGED` 且候选落 `conflict`、批量折算 conflict；
  编辑后载荷复用 after 白名单 + `_after_structure_issues` + 规则复检；suspected_issue 接受 =
  驳回不改题）、`batch_decide`（逐项 `begin_nested()` SAVEPOINT，单项失败只回滚自身；
  `insufficient_evidence`/`source_conflict` 风险标记候选被批量接受整体拒绝；统一提交后
  `invalidate_statistics_cache()`）。
- **REST `app/api/v1/ai_review.py`**：`GET /ai-review/runs`、`GET /ai-review/proposals`、
  `GET /ai-review/proposals/{id}`、`POST /ai-review/proposals/{id}/decision`、
  `POST /ai-review/runs/{run_id}/batch-decision`；`QUESTION_CHANGED`→409、`NOT_FOUND`→404、
  其余→422；全部 `require_admin`；**不挂 AI 开关**（历史暂存数据在开关关闭后仍可审）。
- **前端**：`frontend/src/pages/admin/AdminAiReview.vue`（runs 表 + proposals 多选批量 +
  详情 diff 对话框 + citations 表 + 单项决策 + 驳回意见弹窗；409 提示并刷新）+ 路由
  `/admin/ai-review` + App.vue 后台菜单「AI 审核」入口。
- **测试**：`test_ai_review.py` 13 项 SQLite（ListAndDetail / Decide / Conflict / Batch /
  HistorySnapshot 五组；缓存失效 monkeypatch 打 `ai_review.invalidate_statistics_cache` ——
  按名导入的教训）+ `test_ai_review_live.py` 3 项隔离库真库（含级联验证：暂存引用 RESTRICT
  挡删、正式引用 CASCADE 随删）。快速车道 16 passed（`quick-p5.sh`）。

#### AC-AI-36 真实 Agent 自主恢复演练（6/6 PASS，判定权在审计方）

`scripts/mcp_agent_recovery_drill.py`：真实 uvicorn 子进程 + 独立 HTTP 客户端（每调用新连接），
隔离测试库 + 桩 embedding。8 题 / page_size=2 ⇒ 4 页，两处断线注入都有落点：

- **J1** 工具面自发现（`tools/list` 覆盖审计工具集，不内置 RPC 序列）；
- **J2** 两处真实断线注入各一次（取页响应丢失 + 提交响应丢失：原始 socket 发送后不读响应）；
- **J3** 断线后仅凭 audit status + 客户端已知游标自主恢复（恢复 2 次）；
- **J4** 恢复后重取为幂等重放（页面 `redelivered=true` + 丢失批次原样重放 ≥1）；
- **J5** 收尾完整（completed、checked=交付数、非 partial）；
- **J6** DB 级 `(question_id, kind)` 无重复候选（总候选=8=交付题数）。

首跑暴露并修复的三个**客户端缺陷**：① 漏传 `candidate.base_question_hash` —— 服务端逐项
`BASE_HASH_REQUIRED` 拒绝而客户端静默继续（`submit_audit_proposals` 的逐项 rejection 不是
工具级错误；已加逐项结果留痕防再犯）；② 幂等重放标记误取逐项层（`replayed` 在批次顶层）；
③ 4 题/2 页使提交断线注入无落点（种子改 8 题）。报告归档
`~/acceptance-archive/exam-system/2026-09-29-ai-recovery-drill/`。

#### AC-AI-14 容量基线（Q86 容量取证，2/2 PASS）

`scripts/ai_capacity_baseline.py`（`check_database_target` 守卫；服务端 SQL 造数；
`--seed-only`/`--skip-seed`/`--keep-data` 支持复核与诊断；跑完默认 purge 恢复库内状态）：

- **数据集**：10,000 资料 / **100,000 chunks** / 100,000 条 2560 维 halfvec 向量
  （1000 条随机向量池按 chunk_id 取模分配），余弦 HNSW 索引按 `pg_indexes` 里的实际 DDL
  重建（51.7s），PG 16.15。
- **检索基线（`SearchOutcome.search_ms`，即 AC 口径的「数据库检索部分」，n=50）**：

  | 模式 | P50 | P95 | P99 | max |
  |---|---|---|---|---|
  | **semantic** | **13.98ms** | **15.93ms** | 16.87ms | 16.87ms |
  | keyword | 308.11ms | 353.39ms | 387.40ms | 387.40ms |
  | hybrid | 319.88ms | 400.64ms | 474.61ms | 474.61ms |

  **AC-AI-14 判据：semantic P95 = 15.93ms < 500ms ✅**（阈值余量 31 倍）。
  keyword/hybrid 的成本在 ILIKE 全表扫描（无 trgm 索引），未列入 AC 阈值，如实记录。
- **模型延迟（stub 下界记录）**：P50 5.04ms / P95 6.18ms / max 7.07ms —— 桩只给**下界**，
  真实 llama.cpp 部署后的实测仍归 AC-AI-09 / 外部验收。
- **Q86 大批次**：单 run 累计 200 批 × 5 项 = **1,000 候选**；`get_audit_status` 30 次
  P50 13.31ms / P95 15.92ms / max 20.62ms，**tracemalloc 峰值 ≤0.057MB**、RSS 增量 ≤0.31MB
  （单条聚合 SQL 路径的直接证据）；`finish_bank_audit` 34.5ms、completed、candidate_count=1000。
- **施工中发现并修复的性能缺陷（`_semantic_candidates`，AC-AI-14 的一部分）**：
  初版基线实测 semantic P95=541ms（FAIL）。EXPLAIN 取证定位两个规划器坑：
  ① 范围过滤与距离排序同条 SQL 时（宽 `IN` 列表 / `IN (子查询)` / `EXISTS + ANY(数组)`
  均试过），规划器放弃 HNSW 索引路径退回全表距离计算；② **`ORDER BY distance` 里多一个
  tie-break 排序键（chunk_id）会让索引序匹配失效**，纯单表查询也全表 Seq Scan（10 万行
  550~640ms）。修复：语义腿改「单表索引序前缀（只按 distance 排序）→ PK 批量取版本归属
  → 应用层 scope 过滤 → 不足单调加宽（`hnsw.ef_search` 随批提升，防截断前缀被误判为
  穷尽）」。语义与「先过滤再排序取 top-k」一致（Q76 不变）；平距候选（完全相同向量）在
  截断边界处的取舍不保证稳定，与单条 SQL 的 tie 行为一致。修复后 12-19ms。
  回归：`test_ai_search.py` + `test_ai_mcp_tools.py` 67 passed、`test_ai_search_live.py`
  20 passed（重置隔离库后）。
- 报告归档 `~/acceptance-archive/exam-system/2026-09-29-ai-capacity-baseline/`
  （capacity-report.json：数据集、四组统计、Q86、判定全量留档）。

### 3.40 P5 独立验收与判定修正（2026-09-29）

验收报告：[AiFoundationP5AcceptanceReport.md](AiFoundationP5AcceptanceReport.md)。独立重置专用测试卷后空库升级到 `041 (head)`；P5/P4 真库定向 34 passed、全量 769 passed / 23 skipped / 222 subtests passed，Ruff、compileall、vue-tsc 通过。隔离库默认容量脚本 2/2 PASS：100,000 chunks 的 semantic `search_ms` P95 14.028ms；Q86 1,000 候选 status P95 13.559ms。全链路种子 DRILL PASSED，预设 HTTP 客户端两处断线恢复 6/6 PASS。独立证据在 `/tmp/epcs-acceptance-*-20260929/`。

真库双会话屏障复现 Q98：同题不同 run 两次审批均 accepted，后者覆盖前者；真库复现 Q99：解绑资料后仍复制正式引用；SQLite 复现 Q100：run B 地址可接受 run A item。Q101～Q103 为前端数组编辑、正式引用读取和审核筛选分页的确定缺口。**P5 整体不签收**；旧台账 §3.39 的施工 PASS 仅代表当时覆盖的路径。AC-AI-14 的合成数据阈值通过，真实模型端到端延迟未测；AC-AI-36 的预设客户端恢复通过，Codex/OpenCode 本体中断续跑未测。生产开关维持关闭。

### 3.41 第十三轮整改：Q98～Q103（2026-09-29）

按验收报告 §4 顺序落地，无新迁移（head 保持 `041`）：

- **Q98（P1）审批行锁**：`decide_proposal` 固定锁序——题目行 `SELECT … FOR UPDATE` → 锁内 `with_for_update` 重读候选 → 状态检查 / run 归属校验 / base hash 比对全部在锁内；`batch_decide` 处理顺序按题目 ID 排序（结果按入参顺序返还），并发事务加锁全序一致。真库双会话双线程屏障用例（双轮换先手）钉死「恰好一个 accepted、另一个 `QUESTION_CHANGED`、最终题干与被接受会话一致」。
- **Q99（P1）引用有效性前置复核**：新增 `_ensure_citations_current()`（快照归属 + chunk 版本归属 + 题库绑定启用，绑定行 `FOR UPDATE`），**在 `_apply_to_question` 之前**调用；失败 `CITATION_STALE`（REST 409）零部分写入。首版把校验放在改题之后，SQLite 实测暴露「失败后题目脏对象残留、二次决策哈希漂移」后重排。真库用例：禁用 → 解绑 → chunk 重挂版本 → 恢复后可接受（四态交错）。
- **Q100（P2）批量 run 归属**：`require_run_id` 逐项校验 `item.run_id`，不匹配 `RUN_ITEM_MISMATCH` 且候选不消耗；SQLite + 真库双用例。
- **Q101（P2）数组编辑**：`frontend/src/utils/proposalEdit.ts`（容器字段与后端 `_AFTER_FIELD_TYPES` 同源），组件改用；Vitest 5 项。
- **Q102（P2）正式引用读取面**：`GET /ai-review/citations?question_id=`（仅管理员）+ 审核页「当前正式引用」独立展示区；SQLite 3 断言。
- **Q103（P2）筛选分页**：服务端 `bank_id`/`kind`/`risk_flag`（风险过滤 JSON cast 文本匹配，双方言一致）+ 前端 kind/风险筛选与 runs/proposals 双分页（20/页、50/页，服务端 total 驱动）。

定向回归：`test_ai_review.py` 22 passed（原 13 + 新 9）、`test_ai_review_live.py` 7 passed + 2 subtests（真库并发与四态交错）、Vitest 94 passed（原 89 + 新 5）、vue-tsc rc 0、ruff 全绿。完整判定待审计复核。

### 3.42 第十三轮整改独立审计（2026-09-29）

详见 [AiFoundationThirteenthAuditReport.md](AiFoundationThirteenthAuditReport.md)。专用隔离库从空库升级到 `041`，P5 定向 29 passed / 2 subtests、全量 782 passed / 23 skipped / 224 subtests；Ruff/compileall/vue-tsc 与前端全量 Vitest 94 passed。Q98 不同 item 的行锁冲突、Q99 事先解绑拒绝、Q100 跨 run 拒绝、Q101 数组解析、Q102 管理读取、Q103 分页及 kind/风险筛选均有实现和已测路径。

额外交错复现 Q104：同一 item 的第二管理员在等题目锁前载入旧 pending，锁后 `db.get(..., with_for_update=True)` 未刷新已有对象，首个接受提交后第二个把 item 改为 conflict；Q105：引用检查后 chunk 正文原地更新或改属其他版本，审批仍成功并复制旧引用；Q106：批量重复 item ID 的返回为 0 成功/2 失败，但数据库已接受且缓存失效被跳过。Q103 的批次筛选与页面题库筛选仍缺。**P5 整体不签收**；既有 AC-AI-14/36 外部证据边界不变。

### 3.43 第十四轮整改：Q104～Q106 + Q103 残余（2026-09-29）

按审计 §4 顺序落地，**迁移 `041`→`042`**（`ai_proposal_citations.chunk_content_hash`，nullable——041 旧行跳过正文比对）：

- **Q104（P1）**：锁后候选读取改 `select(...).execution_options(populate_existing=True).with_for_update()` 强制刷新；返回值 `status` 在 commit 前捕获（commit expire 后重读会与并发终态竞跑——审计观察到的 `ok=True,status='conflict'`）。真库四形态：预读旧 pending 后 accept/accept、accept/reject（B 均得 `PROPOSAL_ALREADY_REVIEWED`，终态保持）、双线程 barrier 竞速（恰好一个成功）、单项后批量（折算失败不改写）。
- **Q105（P1）**：`_ensure_citations_current` 按 chunk ID 稳定排序逐一 `FOR UPDATE` 锁行后再校验；新增提交时哈希比对（版本没变但正文被 `store_chunks` 原地改写也能发现）；锁持有至提交。真库：先改后审（正文/重挂两变体 → `CITATION_STALE` 零写入）、先审后改（持锁提交成功，引用为接受时快照，变更随后生效）。
- **Q106（P1）**：入口拒绝重复 item ID（按整数归一化判重，`DUPLICATE_ITEM_IDS`→422），纯重复/混合整批拒绝；合法批次缓存失效由真实成功数触发（spy 断言）。
- **Q103 残余**：服务/API 增加 `batch_id` 筛选；新增 `GET /ai-review/batches?run_id=`（含 item_count/pending_count）；候选视图补 `batch_id`；页面批次下拉、题库 ID 筛选（跨 run 模式下批量按钮禁用）与表格批次列。

定向回归：`test_ai_review.py` 27 passed（+3：存哈希/改哈希拒绝/旧行放行）、`test_ai_review_live.py` 9 passed + 8 subtests、Vitest 94、vue-tsc rc 0。第十五轮门禁全绿（归档 `2026-09-29-ai-fifteenth/`）：pytest 默认 693/119/185、注入 789/23/230、unittest OK(117)、DRILL head 042 PASSED、迁移车道 4、fullchain rc 0、harness 22 项。完整判定待审计复核。

### 3.44 第十四轮整改独立审计（2026-09-29）

详见 [AiFoundationFourteenthAuditReport.md](AiFoundationFourteenthAuditReport.md)。专用隔离库空库升级至 `042`；全量 793 passed / 23 skipped / 230 subtests，Ruff/compileall/vue-tsc 通过、Vitest 94 passed。Q104、Q106 指定路径通过，Q105 新候选哈希校验独立真库对照通过。

新增 Q107（P1）：041 旧引用哈希 NULL，chunk 正文/哈希改写后仍被接受并写旧摘录；新候选相同场景返回 `CITATION_STALE`。新增 Q108（P2）：无 run 时题库筛选不可达，跨题库查询可携带旧 run 批次。Q103 页面未完整签收；Q105 先审后改线程测试未确定性观测获锁与等待。**P5 整体不签收**；AC-AI-14/36 外部证据边界不变。

### 3.45 第十五轮独立审计：正式引用真实性（2026-09-29）

代码 HEAD 仍为 `807765f`，未出现新的业务提交；工作树只有上轮审计文档。本轮定向审批真库 36 passed / 8 subtests；额外真库复现 Q109（同题同 chunk 二次接受后正式摘录仍为旧值）和 Q110（伪造摘录可提交、接受并进入正式引用）。详见 [AiFoundationFifteenthAuditReport.md](AiFoundationFifteenthAuditReport.md)。Q107/Q108 未整改，Q105 双顺序锁等待证据仍待补。**P5 整体不签收**；全量 793 passed / 23 skipped 与前端 94 passed 是上轮对同一 HEAD 的证据，本轮未重跑。

### 3.46 第十五轮整改：Q107～Q110 + Q105 证据补强（2026-09-30）

按审计指定顺序 Q107 → Q110 → Q109 → Q108 → Q105 落地；无新迁移（head 保持 `042`）。

- **Q107（P1）**：`_copy_citations` 写入前拒绝 `chunk_content_hash IS NULL` 的旧候选引用（升级前 041 行），错误码 `CITATION_HASH_MISSING`（409）；候选保持 `pending`、正式引用**零部分写入**。受控流程为驳回后重新提交（提交时按当前正文补哈希），不做事后回填——升库远期假想路径由此关闭。真库用例：`test_legacy_null_hash_citation_refused_then_resubmit_on_postgres`（拒绝 → 重提交 → 接受全链）。
- **Q110（P1）**：摘录真实性双防线，共享 `_excerpt_issue`——提交侧 `ai_audit._validate_item` 与审批侧 `ai_review._ensure_citations_current` 同源判定：剥掉首尾省略号后核心必须是 chunk 正文的**逐字连续子串**；空摘录 `CITATION_EXCERPT_EMPTY`、内部省略号或非子串 `CITATION_EXCERPT_MISMATCH`。伪造摘录在提交与接受两处都被结构化拒绝，SQLite 与真库双车道覆盖。
- **Q109（P1）**：`_copy_citations` 对已存在的 `(question_id, chunk_id, ordinal)` 行**替换** `excerpt`/`source_version_id`（不再跳过更新），审批结果与 REST 响应新增 `citations_updated`（新插入仍计 `citations_copied`）；同题同 chunk 二次接受后正式摘录为当次值。真库用例：`test_second_accept_replaces_formal_citation_on_postgres`。
- **Q108（P2）**：题库筛选独立于运行视图——`bankFilter` 有值时批次下拉隐藏、请求不带 `run_id`/`batch_id`、批量按钮禁用；选中运行行清空 `bankFilter`（两种视图互斥）。候选/正式引用表补"原文预览"列（`chunk_preview`）；`handleApiError` 补三个新错误码分支。组件测试 `AdminAiReview.test.ts` 3 项（跨运行查询参数、切题库清批次、选运行退题库视图）。
- **Q105（P1）证据补强**：`_wait_for_blocking` 改用 `pg_blocking_pids`（AUTOCOMMIT 探测连接轮询）直接观测锁等待方向，替代固定 sleep 推断；修复被观测线程 pid 尚未写入时一次性取值导致的误判（改为轮询循环内实时解析）。真库四变体（content/version × change_first/review_first）全绿。

门禁（L3）：后端全量 **794 passed / 23 skipped / 230 subtests**（专用隔离库 `AI_TEST_DATABASE_URL` 注入真库车道）；`ruff check app tests ../scripts`、`compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **97 passed**（含新增 3 项）；定向真库 `test_ai_review_live.py` **11 passed / 8 subtests**。

⚠️ 环境坑：WSL 中存在小写 `no_proxy`（覆盖大写 `NO_PROXY=*`）与 http(s)_proxy，DNS 不可达用例会被代理接住误报为 HTTP 错误；复跑需 `env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u no_proxy -u NO_PROXY` 清空代理变量。

完整判定待审计复核；浏览器点击验收与真实 Agent/真实模型证据边界不变。

### 3.47 第十六轮独立审计：第十五轮整改复核（2026-09-30）

详见 [AiFoundationSixteenthAuditReport.md](AiFoundationSixteenthAuditReport.md)。本轮复核尚未提交的工作树整改：专用隔离库全量 **794 passed / 23 skipped / 230 subtests**，前端 **97 passed**，Ruff/compileall/vue-tsc 通过。Q107～Q110 指定复现场景通过；Q105 四变体已有 `pg_blocking_pids` 锁等待证据。

新增 Q111（P2）：改用不同 chunk 的第二候选接受并改答案后，旧、新正式引用仍并列显示为当前依据；需明确当前引用与历史出处的契约。新增 Q112（P2）：旧题库请求在切到运行视图后晚返回，覆盖当前列表；一次性组件测试按保护断言失败，文件已删除。**P5 整体不签收**；真实模型/真实 Agent 外部证据边界不变。

### 3.48 第十六轮整改：Q111 + Q112（2026-09-30）

按审计顺序「先定 Q111 语义与事务/读取契约，再修 Q112 守卫」落地；无新迁移（head 保持 `042`）。

- **Q111（P2）正式引用集合语义定案：当前依据集合**：`question_source_citations` 整表即题目的**当前依据集合**——接受候选在同一审批事务内**替换整题引用集合**：本次未使用的旧行删除（不同 chunk 组合）、同 `(question_id, chunk_id, ordinal)` 行替换版本/摘录（Q109 语义）、新键插入；历次接受的来源溯源走审计记录，不保留行级历史。`ReviewOutcome`、单项与批量 REST 响应新增 `citations_removed`；模型与服务 docstring 同步契约。SQLite 用例 `test_switch_to_another_chunk_replaces_whole_citation_set`（copied=1/removed=0 → 换 chunk 二接受 → copied=1/updated=0/removed=1、库内仅 1 行）；真库回归 `test_switch_to_another_chunk_replaces_citation_set_on_postgres`（先接受 93151 → 第二候选改用 93152 → accepted 后 `copied=1 / removed=1`、库内仅 1 行为 93152、`GET /ai-review/citations` 同步）。
- **Q112（P2）乱序响应守卫**：`loadProposals()` 增递增请求序号（`proposalsRequestSeq`）——发请求与清空视图都推进序号；响应仅在序号匹配时写列表/总数，`loading` 归最新请求管控；`selectRun(null)` 清空路径同样推进序号使在途请求失效。组件测试 `AdminAiReview.test.ts` 增 2 项：审计复现场景（旧题库响应晚返回不覆盖运行视图列表）、清空视图后晚返回不写列表（该文件共 5 项）。

门禁（L3）：后端全量 **796 passed / 23 skipped / 230 subtests**（专用隔离库注入真库车道，较上轮 +2 = 新增两项 Q111 用例）；`ruff check app tests ../scripts`、`compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **99 passed**（较上轮 +2 = 新增两项 Q112 用例）；定向真库 `test_ai_review_live.py` **12 passed / 8 subtests**。

完整判定待审计复核；浏览器点击验收与真实 Agent/真实模型证据边界不变。

### 3.49 第十七轮独立审计：第十六轮整改复核（2026-09-30）

详见 [AiFoundationSeventeenthAuditReport.md](AiFoundationSeventeenthAuditReport.md)。独立专用真库全量 **796 passed / 23 skipped / 230 subtests**，前端 **99 passed**，Ruff/compileall/vue-tsc 通过。Q111 换用不同 chunk 的指定整组替换路径与 Q112 候选列表乱序守卫通过。

新增 Q113（P1）：已有来源的题目接受无引用 format_fix 后，正式引用从 1 行降为 0 行，`citations_removed=1`；需定义非事实性修改的引用继承规则。新增 Q114（P2）：运行 B 批次先返回 `[6]`，运行 A 旧响应晚返回把批次覆盖为 `[5]`；一次性组件保护断言失败，文件已删除。**P5 整体不签收**；真实模型与真实 Agent 外部证据边界不变。

### 3.50 第十七轮整改：Q113 + Q114（2026-09-30）

按审计顺序「先明确无引用非事实性修改的引用继承规则并修 Q113，再让批次加载遵守当前 run 的响应序号以关闭 Q114」落地；无新迁移（head 保持 `042`）。

- **Q113（P1）引用继承规则**：`_copy_citations` 对**空引用候选早退**（`return 0, 0, 0`）——本次候选未主张新依据（非事实类允许无 citation）时，原引用集合零写入、原样保留；事实/答案/解析类候选在提交时强制携带 citation（`CITATION_REQUIRED_KINDS`，incoming 必非空），仍走 Q111 整组替换。即「无新证据 + 仅格式/结构/语言修改 = 保留既有正式来源；事实/答案/解析变化 = 替换规则」。SQLite `test_accept_without_citations_keeps_existing_citation_set`（accept/accept_edited × format/structural/language 四形态：`removed=0`、库内原行保留、读取接口一致）；真库 `test_accept_format_fix_without_citations_keeps_citation_set_on_postgres`（先建 1 行正式引用 → 无引用格式修正接受 → `removed=0`、93151 仍在、`GET /ai-review/citations` 一致）。
- **Q114（P2）批次/运行列表乱序守卫**：`loadBatches()` 增递增请求序号（`batchesRequestSeq`）——响应仅在序号匹配时写 `batches` 与 `loading`；`selectRun(null)` 清空路径同样推进序号使在途批次请求失效。按审计建议核对运行列表：`loadRuns()` 加同款 `runsRequestSeq` 守卫（刷新/翻页交错时旧响应不改写当前分页）。组件用例 `AdminAiReview.test.ts` 增 3 项：A/B 批次乱序（B 的 `[6]` 不被 A 晚到的 `[5]` 覆盖，审计复现场景）、清空运行后旧批次响应不写回、运行列表刷新交错旧响应不改写分页（该文件共 8 项）。

门禁（L3）：后端全量 **798 passed / 23 skipped / 234 subtests**（专用隔离库注入真库车道，较上轮 +2 = 新增两项 Q113 用例）；`ruff check app tests ../scripts`、`compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**（较上轮 +3 = 新增三项 Q114 用例）；定向真库 `test_ai_review_live.py` **13 passed / 8 subtests**。

完整判定待审计复核；浏览器点击验收与真实 Agent/真实模型证据边界不变。

### 3.51 第十八轮独立审计：第十七轮整改复核（2026-09-30）

详见 [AiFoundationEighteenthAuditReport.md](AiFoundationEighteenthAuditReport.md)。独立专用真库全量 **798 passed / 23 skipped / 234 subtests**，前端 **102 passed**，Ruff/compileall/vue-tsc 通过；隔离库 Alembic `042`。Q113 无引用纯格式修正保留来源、Q114 批次/运行列表乱序守卫的指定复现场景通过。

新增 Q115（P1）：提交侧只按候选类型要求引用，而修改载荷可改答案；真库先建支持 A 的正式引用，再以无引用 `format_fix` 分别走 `accept` 和 `accept_edited` 改答案 B，审批均 accepted 且保留支持 A 的旧引用。**AC-AI-32 与 P5 整体不签收**。下一步应在提交与审批两处按实际变更执行同源证据规则，并补普通接受、编辑后接受及批量路径的零部分写入回归。真实模型与真实 Agent 外部证据边界不变。

### 3.52 第十八轮整改：Q115（2026-10-01）

按审计指定方向「提交与审批两处按实际变更字段与变更后内容执行同源证据策略」落地；无新迁移（head 保持 `042`）。

- **Q115（P1）两层同源证据规则**：`ai_audit` 新增 `EVIDENCE_REQUIRED_FIELDS = ("answer", "explanation", "options")` 与共享判定 `_changed_evidence_fields(question, after)`（after 值与当前题目值**实际不等**才算变更，值相等视为未变）。提交侧 `_validate_item`：非 `suspected_issue` 候选无 citation 且改动任一证据字段 → `CITATION_REQUIRED_FOR_EVIDENCE`；审批侧 `decide_proposal` 复用同一判定复拦——检查点在 after 白名单校验之后、引用有效性复核与改题之前（accept 取候选载荷、`accept_edited` 取 `edited_after` 最终载荷），拒绝时题目、正式引用、候选终态**零部分写入**：单项抛 `ToolInputError` 不改态、批量折算逐项失败由 SAVEPOINT 隔离。`content`/`tags` 为展示性字段：无引用的格式/结构/语言候选仍可修改（Q113 保留语义，由管理员 diff 人工复核）；选项（options）已纳入机械边界（值不等即需引用）。前端 `handleApiError` 增该错误码分支（错误提示 + 刷新列表）。
- **测试**：SQLite `test_ai_review.py::EvidenceRequirementTests` 4 项——提交侧 answer/explanation/options 三类无引用被拒 + 值未变 answer 与 content/tags 放行 + 带引用 answer_fix 放行；审批侧 content-only 无引用候选 `accept_edited edited_after={"answer": "B"}` 被拒（候选 pending、答案仍 A、0 引用、题干无部分写入）、绕过提交校验直接插入的候选普通 accept 同样被拦；带引用候选改答案接受后引用整组替换（copied=1 / removed=1）；批量合法项成功 + 非法项 `CITATION_REQUIRED_FOR_EVIDENCE` 且零写入（SAVEPOINT 隔离）。真库 `test_ai_review_live.py::test_no_citation_format_fix_cannot_change_answer_on_postgres` 四步——a) 事实候选先建 chunk 93151 正式引用支撑 A；b) 无引用 `format_fix` 改答案 B 在提交侧被拒（`staged_count=0`）；c) content-only 无引用候选 `accept_edited` 改 B 被拒、候选保持 pending、答案仍 A、正式引用仍 1 行 93151，原载荷 accept 通过；d) 携带 chunk 93152 引用的 answer_fix 接受 → `applied_fields=["answer"]`、`copied=1 / removed=1`、库内仅剩 93152。

门禁（L3）：后端全量 **803 passed / 23 skipped / 239 subtests**（专用隔离库注入真库车道，较上轮 +5 = 4 项 SQLite 新用例 + 1 项真库用例）；`ruff check app tests ../scripts`、`compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**（7 文件，与上轮持平 = 前端仅错误提示分支、无新增组件用例）；`git diff --check` 通过；定向 `EvidenceRequirementTests` + `test_ai_mcp_audit.py::ValidateSubmitTests/AfterPayloadTests`（既有用例补引用后）**21 passed / 16 subtests**。

完整判定待审计复核；真实模型与真实 Agent 外部证据边界不变。

### 3.53 第十九轮独立审计：第十八轮整改复核（2026-10-01）

详见 [AiFoundationNineteenthAuditReport.md](AiFoundationNineteenthAuditReport.md)。独立专用真库全量 **803 passed / 23 skipped / 239 subtests**，前端 **102 passed**，Ruff/compileall/vue-tsc 通过；隔离库 Alembic `042`。Q115 对 `answer`、`explanation`、`options` 的无引用实际变更在提交与审批两层被拦，旧候选与批量 SAVEPOINT 路径已有回归；指定场景通过。

新增 Q116（P1）：`content` 被视为展示字段，无引用 `format_fix` 可把牛顿定律题干改成质能方程，提交 `staged_count=1`、审批 `accepted`，答案仍 A、正式来源仍为牛顿定律 chunk 93151。**AC-AI-32 与 P5 整体不签收**。需为无引用题干修改定义可核验的纯排版范围或要求有效引用，再复验普通、编辑后和批量接受。真实模型与真实 Agent 外部证据边界不变。

### 3.54 第十九轮整改：Q116（2026-10-01）

按审计指定方向「将 `content` 视为潜在事实字段：无引用时仅允许服务端能确定的纯排版变换，其余题干变化要求有效引用；提交与审批使用同一规则，覆盖普通接受、编辑后接受、批量接受和旧候选」落地；无新迁移（head 保持 `042`）。

- **Q116（P1）题干纳入同源证据判定**：`ai_audit` 在 `_changed_evidence_fields(question, after)` 中把 `content` 按**潜在事实字段**处理——无引用候选仅当题干变化是服务端可机械判定的**纯排版变换**时才放行，否则与 `answer`/`explanation`/`options` 同等要求 citation。纯排版的机械判据 `_is_typography_only(before, after)`：两侧先做 `NFKC` 宽度折叠，再去掉全部空白字符与标点（Unicode 类别 `P*`，数学/单位符号 `S*` **保留**以拦截 `=`→`*` 之类的运算符改写），比较**信息字符序列**与**数字串切分**（`re.findall(r"\d+", core)`）是否完全一致——标点搬运改数值（`0.5`→`05`、`1/2`→`12`）因数字串不同被拒。提交侧 `_validate_item`（validate 与 submit 同源）与审批侧 `decide_proposal`（accept 取候选载荷、`accept_edited` 取 `edited_after` 终稿）**共用**该判定，错误码复用 `CITATION_REQUIRED_FOR_EVIDENCE`；审批检查点在 after 白名单校验之后、`_ensure_citations_current`/`_apply_to_question`/`_copy_citations` 之前 ⇒ 拒绝时题目、正式引用、候选终态**零部分写入**，批量由 SAVEPOINT 逐项隔离。**能力收窄（已文档化）**：无原文运行下题干字符级改写（错别字、语言改写等）不再能经 AI 流程自动接受，需管理员在题目编辑页人工完成——这是「无引用只允许纯排版」的直接后果。
- **测试**：SQLite `test_ai_review.py::EvidenceRequirementTests` —— 提交侧新增题干改考点（第十九轮复现场景）、单字改写（`牛顿`→`爱因斯坦`）、数字串切分（`"波长约为 0.5 米。"`）三类无引用拒绝样本 + submit 侧整项拒绝（`staged_count=0`），放行样本收敛为值未变 `answer`、纯展示 `tags`、题干纯排版（追加句末标点、`？`→`?`、宽度折叠）；审批侧新增 `accept_edited` 题干改写被拒、旧候选（`legacy-stem`，直接插入、无引用、改题干）在 accept 与 accept_edited 两路径均被拒且题干零写入、原载荷（纯排版）接受后题干等于原值 + 句末标点；批量用例 `test_batch_evidence_violation_isolated_by_savepoint` 增一条无引用改题干非法项，断言 `failed_count=2`、`CITATION_REQUIRED_FOR_EVIDENCE`、题干与答案零写入。既有用例同步改为纯排版载荷（`fix_candidate`、`test_before_snapshot_is_server_built`、真库 Q113/Q115 后缀）。真库新增 `test_ai_review_live.py::test_no_citation_cannot_rewrite_stem_on_postgres` 三形态——a) 事实候选先建 chunk 93151 正式引用；b) 无引用改题干考点在提交侧被拒（`staged_count=0`）；c) 提交侧防线之前落库的旧候选（无引用、改题干）普通 accept 被拒、题干与正式引用零部分写入、候选保持 pending；d) 无引用纯排版改题干接受成功且 93151 保留（`removed=0`）。

门禁（L3）：后端全量 **804 passed / 23 skipped / 247 subtests**（专用隔离库注入真库车道，较上轮 +1 项真库用例、子测试 +8）；`ruff check app tests ../scripts`、`compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**（7 文件，与上轮持平 = 前端仅错误提示分支、无新增组件用例）；`git diff --check` 通过。

完整判定待审计复核；浏览器点击验收与真实 Agent/真实模型证据边界不变。


### 3.55 第二十轮独立审计：第十九轮整改复核（2026-10-03）

详见 [AiFoundationTwentiethAuditReport.md](AiFoundationTwentiethAuditReport.md)。独立专用真库全量 **804 passed / 23 skipped / 247 subtests**，前端 **102 passed**，Ruff/compileall/vue-tsc 通过；隔离库 Alembic `042`。Q116 将 `content` 纳入同源证据判定，普通改字、改考点的提交与审批指定路径通过，旧候选和批量路径有回归。

新增 Q117（P1）：所谓纯排版判据删除 ASCII 负号（Unicode `Pd`），并将上标 `²` 经 NFKC 折叠成普通 `2`。纯函数将 `-5°C`→`5°C` 和 `2²=4`→`22=4` 均判为无引用可放行；真库复现前一例：提交 `staged_count=1`、审批 `accepted`，答案 A 与支持旧 `-5°C` 的正式来源不变。**AC-AI-32 与 P5 整体不签收**。需收紧安全排版变换白名单并复验负号、指数及数值表达式。真实模型与真实 Agent 外部证据边界不变。

### 3.56 第二十轮整改：Q117（2026-10-03）

按审计指定方向「无引用可接受的排版变化使用明确的安全变换白名单；负号、上标/下标、数学式、单位及数值分隔符保留语义或按上下文判定，避免整类标点丢弃及广义兼容折叠」落地；无新迁移（head 保持 `042`）。

- **Q117（P1）排版判据改为安全变换白名单**：`_typography_shape()` 不再对整段文本做广义 `NFKC`、也不再删除全部 Unicode `P*` 标点，只做两类白名单变换——①**宽度折叠**：仅全角 ASCII 变体（U+FF01–U+FF5E）→ ASCII；②**忽略**：空白与句读装饰，各带上下文例外（数字间空白与数字间 `。` 按**数值分隔符**保留；`！？!?` 紧邻 ASCII 字母/数字时按**符号语义**保留，阶乘 `n!` 与代码 `a?b:c` 不被吞掉）。负号 `-`、小数点 `.`、分数 `/`、百分号 `%`、乘号 `*`、千分位 `,`、单位连字 `℃`、上标/下标 `²`/`₂` 一律保留语义（`-5°C`≠`5°C`、`2²`≠`22`、`0.5`≠`05`、`1 000`≠`1000`）——第二十轮审计的两处漏拦（删负号、折上标）自此关闭。提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选）继续共用同一判定，错误码仍为 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点仍在改题/写引用之前 ⇒ 拒绝零部分写入。
- **测试**：SQLite `test_ai_review.py::EvidenceRequirementTests` 新增纯函数白名单表 13 例（负号/上标/下标/小数点/千分位/数字间空白/阶乘/单位连字负样本 + 宽度折叠、空白、句读装饰正样本）与审计复现路径 `test_minus_sign_stem_rewrite_without_citations_rejected`（validate/submit 同源拒绝、旧候选普通 accept 拒绝且题干/答案/正式引用零部分写入、`？`→`?` 排版变换无引用放行）；真库新增 `test_ai_review_live.py::test_no_citation_minus_sign_stem_rewrite_rejected_on_postgres` 三形态——a) 先建 93151 正式来源后无引用删负号提交侧拒（`staged_count=0`）；b) 旧候选普通 accept 被拒、题干/答案/引用零部分写入；c) 白名单内排版变换接受成功且 93151 保留（`removed=0`）。

门禁（L3）：后端全量 **807 passed / 23 skipped / 260 subtests**（较上轮 +3 项用例、子测试 +13，真库车道注入专用隔离库）；`ruff check app tests ../scripts`、`compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**（与上轮持平，无前端改动）。

完整判定待审计复核；负号/上标相关的无引用题干改写由此一律要求引用（与 Q116 的能力收窄同口径）。

### 3.57 复核前自查加固：同类 NFKC 扫雷 + 边界用例（2026-10-04）

> 非审计要求，属复核前主动加固（判定权在审计方）。范围：全仓「文本等价判定」同类问题扫雷 + Q117 白名单边界用例 + 哈希归一化收窄。

- **同类扫雷**：全仓生产代码的广义 `NFKC` 只剩 `source_extract.normalize_for_hash`（chunk 内容哈希，驱动「重跑抽取未变化则保留原行/不重建向量」与引用时效 Q105）。它与 Q117 属同类风险（`2²`≡`22`、`℃`≡`°C` 会被折成同一哈希），但接受安全线不依赖它（`_excerpt_issue` 原文逐字核对在提交/审批两层）。**已收窄为与 Q117 同一条白名单**：仅全角 ASCII 变体（U+FF01–U+FF5E）宽度折叠 + 空白折叠；`℃`/`²`/罗马数字等兼容折叠改按**内容变化**处理（更保守：重跑抽取会重建该 chunk，引用按 Q105 时效规则提示）。`_excerpt_issue`、`_changed_evidence_fields`、`_typography_shape` 已核对无同类漏拦。
- **边界用例**：`test_ai_review.py::test_typography_whitelist_keeps_semantic_characters` 13→19 例——新增 U+2212 数学减号与 ASCII 负号不等价、U+2010/U+2011 连字符族不等价、NBSP 数值分隔保留、`×`/`*` 运算符码位不等价；全角负号 `－`（U+FF0D）与全角百分号 `％`（U+FF05）宽度折叠放行。`test_source_extract.py` 新增 `test_hash_treats_compat_folds_as_content_changes`（`2²`≠`22`、`H₂O`≠`H2O`、`20℃`≠`20°C`），宽度/空白容差用例补表意空格（U+3000）。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：pytest **808 passed / 23 skipped / 266 subtests**；`ruff check app tests ../scripts` 与 `compileall -q app` 通过。无新迁移（head 保持 `042`）。

### 3.58 第二十一轮独立审计：Q117 整改与归一化加固复核（2026-10-04）

详见 [AiFoundationTwentyFirstAuditReport.md](AiFoundationTwentyFirstAuditReport.md)。独立专用真库全量 **808 passed / 23 skipped / 266 subtests**，前端 **102 passed**，Ruff/compileall/vue-tsc 通过；隔离库 Alembic `042`。Q117 的删负号、折上标指定路径通过；`source_extract.normalize_for_hash` 收窄到全角 ASCII 宽度折叠与空白折叠，`2²`/`22`、`℃`/`°C` 已测不等价。含兼容字符的既有 chunk 下次重抽取可能保守重建，此运行影响未在真实资料副本专项演练。

新增 Q118（P1）：`_typography_shape` 只在 `!` 邻接 ASCII 字母/数字时保留它，括号后阶乘 `(5)!`→`(5)`、非 ASCII 数字 `٥!`→`٥` 均误判为纯排版。真库复现前一例：无引用 `format_fix` 提交 `staged_count=1`、审批 `accepted`，答案 A=120 与支持 `(5)!` 的正式来源不变。**AC-AI-32 与 P5 整体不签收**。需收紧 `!` 忽略规则，补数学式正反边界及初始来源匹配的真库回归。真实模型与真实 Agent 外部证据边界不变。

### 3.59 第二十一轮整改：Q118（2026-10-04）

按审计指定方向「默认保留 ASCII `!` 或将其忽略限制在服务端能确认的句末用法；数学表达式的括号、上下标及非 ASCII 数字邻接应要求引用；补纯函数与真库零部分写入回归，并让真库夹具的初始原文与题干一致」落地；无新迁移（head 保持 `042`）。

- **Q118（P1）句读保留条件补表达式符号语境**：`_typography_shape()` 的 `！？!?` 分支由「紧邻 ASCII 字母/数字才保留」改为 `_expression_context(char, left, right)`（左右取**最近非空白**邻居）：①默认分支——任一邻居为 ASCII 字母/数字（`n!`）、**任意**数字（含非 ASCII 数字 `٥` 与上标/下标 `²`/`₂`）、或非 CJK 字母（`α`）即保留；②**仅对 `!`** 追加表达式符号规则——邻居命中 `)]}=<>+-*/^%`（`_EXPRESSION_NEIGHBORS`，必须是 frozenset，空邻居不得误命中）即保守保留：阶乘 `(5)!`、不等号 `(5)!=120`、句中括注后 `！`（`（见解析）！`）。**非对称设计**（施工方语义决策，供审计方复核）：`?` 不套用表达式符号规则——中文句末括注后的 `？`（`（已修正）？`）仍是断句装饰（否则会回归既有端到端用例），而 `?` 的运算符用法（`a?b:c`/`(x)?y`）右侧本就是操作数、由默认分支覆盖。CJK 邻接（`什么？`/`对的！`）与句末/空白照旧忽略。提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选）继续共用 `_changed_evidence_fields`，错误码 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点仍在改题/写引用之前 ⇒ 拒绝零部分写入。
- **测试**：SQLite `test_ai_review.py::EvidenceRequirementTests` 白名单表新增 6 反例（`(5)!`、全角 `（5）！`、`٥!`、`α!`、`(5)!=120`、`（已修正）！`）与 3 正例（`(5)!` 两类排版折叠、CJK 句末叹号），审计复现路径 `test_factorial_stem_rewrite_without_citations_rejected`（validate/submit 同源拒绝且 `staged_count=0`、旧候选普通 accept 拒且题干/答案/正式引用零部分写入、白名单变换无引用放行）；真库 `test_ai_review_live.py::test_no_citation_factorial_stem_rewrite_rejected_on_postgres` 三形态——a) 题干 `求 (5)! 的值。` 先经带引用候选建立 93154 阶乘来源（答案 B→A）后，无引用删 `!` 提交侧拒（`staged_count=0`）；b) 旧候选普通 accept 被拒、题干/答案/引用零部分写入；c) `求(5)!的值?` 无引用接受成功且 93154 保留（`citations_removed=0`）。
- **Q117 真库夹具修正**（审计要求）：初始来源改用专用温度 chunk 93153（`气温对比：-5°C 低于零度…`）且先设题干再建引用，使初始原文与题干一致；最终断言来源键 `[(93153, VERSION_ID)]`。

门禁（L3）：后端全量 **810 passed / 23 skipped / 275 subtests**（较上轮 +2 项用例，子测试 266→275，真库车道注入专用隔离库）；`ruff check app tests ../scripts`、`compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**（与上轮持平，无前端改动）。

完整判定待审计复核；`!`/`?` 非对称保留规则为施工方语义决策（真实数据中 `?` 无后缀运算符用法），供审计方复核。

### 3.60 第二十二轮独立审计：Q118 整改复核（2026-10-04）

详见 [AiFoundationTwentySecondAuditReport.md](AiFoundationTwentySecondAuditReport.md)。Q118 指定阶乘反例 `(5)!`→`(5)` 已被排版白名单正确拒绝；Q117 真库夹具初始来源与题干对齐。新增 Q119（P1）：同一 `_expression_context()` 把正则可选量词 `(a)?`→`(a)` 和前置否定 `!(x)`→`(x)` 误判为纯排版。专用 PostgreSQL 复现前者：先建支持 `(a)?` 的正式引用与答案 A，再无引用提交 `format_fix` 删除 `?`，候选成功暂存、普通审批 accepted，答案和旧来源仍保留。**AC-AI-32 与 P5 整体仍不签收**。需把 ASCII `?`/`!` 的表达式语义默认保留或限定可机械确认的句读例外，并补真库拒绝与零部分写入回归。真实模型与真实 Agent 外部证据边界不变。独立门禁结果见报告 §3。

### 3.61 第二十二轮整改：Q119（2026-10-04）

按审计指定方向「ASCII `?`/`!` 默认保留、断句装饰只留可机械确认的例外；避免宽度折叠先抹掉 ASCII/全角区别；补 `(a)?`、`!(x)`、`（已修正）？` 正反样本与真库拒绝/零部分写入回归」落地；无新迁移（head 保持 `042`）。

- **Q119（P1）句读保留翻转为默认保留 + 两条例外**：`_typography_shape()` 的 `！？!?` 分支改为——①默认**保留**；②断句装饰例外只有两条：左邻为 CJK 汉字（`什么？`/`对的！`），或字符为全角 `？` 且左邻为全角 `）`（`（已修正）？`）；③`!`/`！` 的表达式符号邻接集合（`_EXPRESSION_NEIGHBORS`）补入开括号，`!(x)` 按符号保留。判定改为**基于原字符**（不再先整体宽度折叠），仅保留字符输出时才 `_fold_width` 折叠——ASCII/全角的区别不再被提前抹掉，`（已修正）？` 的例外得以在原字符上机械确认。正则 `(a)?`→`(a)`、逻辑 `!(x)`→`(x)` 题干改写两层同源要求 citation（`CITATION_REQUIRED_FOR_EVIDENCE`），拒绝零部分写入。
- **测试**：SQLite `test_ai_review.py::EvidenceRequirementTests` 白名单表新增 3 反例（`(a)?`→`(a)`、`!(x)`→`(x)`、`a?b:c`→`ab:c`）与 3 正例（`(a)?`、`!(x)` 的去空白折叠；`（已修正）？` 保留句末问号），专用用例 `test_regex_quantifier_and_negation_stem_rewrites_rejected`（validate/submit 同源拒绝且 `staged_count=0`、旧候选普通 accept 拒且题干/答案/正式引用零部分写入、两条放行样本）；真库 `test_no_citation_regex_quantifier_rewrite_rejected_on_postgres` 六形态——a) `(a)?` 删量词提交侧拒；b) 旧候选普通 accept 拒且题干/答案/引用零写入；c) `accept_edited` 改删量词版按终稿重判被拒、候选保持 pending；d) 批量 accept 拒（`accepted_count=0`）；e) `!(x)` 提交 + 普通接受双拒；f) 暂存的白名单排版候选普通 accept 成功且 93155 保留（`citations_copied=0`、`removed=0`）。

门禁（L3）：后端全量 **812 passed / 23 skipped / 281 subtests**（较上轮 +2 项用例、子测试 275→281，真库车道注入专用隔离库）；`ruff check app tests ../scripts`、`compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**（与上轮持平，无前端改动）。

完整判定待审计复核；「全角 `？` + 左邻全角 `）`」的例外口径为施工方按审计方向划定（对应 `（已修正）？` 的机械可确认边界，区别于 ASCII `?` 一律保留），供审计方复核。

### 3.62 第二十三轮独立审计：Q119 整改复核（2026-10-04）

详见 [AiFoundationTwentyThirdAuditReport.md](AiFoundationTwentyThirdAuditReport.md)。Q119 指定 `(a)?`→`(a)`、`!(x)`→`(x)` 反例已被正确拒绝，提交、旧候选普通接受、编辑后接受与批量拒绝用例均通过。新增 Q120（P1）：`_expression_context()` 的“左邻 CJK 汉字即断句”例外把正则 `汉?`→`汉` 误判为纯排版。专用 PostgreSQL 复现：先建支持 `汉?` 的正式来源与答案 A，再无引用提交 `format_fix` 删除 `?`，候选 `staged_count=1`、普通审批成功，答案和旧来源仍保留。**AC-AI-32 与 P5 整体仍不签收**。需默认保留 ASCII `?`/`!` 或建立能排除 CJK 正则/代码表达式的可验证句读例外，并补真库拒绝与零部分写入回归。真实模型与真实 Agent 外部证据边界不变。独立门禁：专用真库全量 **812 passed / 23 skipped / 281 subtests**、前端 **102 passed**，Ruff/compileall/vue-tsc 通过，Alembic `042`。

### 3.63 第二十三轮整改：Q120（2026-10-04）

按审计指定方向「默认保留 ASCII `?`/`!`，中文句读放行限定到明确的全角标点与可验证位置；补 `汉?`→`汉` 纯函数与真库提交、旧候选普通接受、编辑后接受、批量接受拒绝及零部分写入回归，同时保留中文句末标点正例」落地；审计裁决 `？`→`?` 换算正例与「全角句读可忽略」逻辑不可共存 ⇒ **弃换算正例、保全角句读正例**；无新迁移（head 保持 `042`）。

- **Q120（P1）ASCII `?`/`!` 在汉字后翻转为默认保留（中文断句只认全角）**：`_expression_context()` 的 CJK 分支改为 `return char in "?!"`——汉字在正则/代码里也是普通字符（`汉?` 量词、`值!` 逻辑非的书写变体），ASCII `?`/`!` 不再当断句丢弃；可忽略句读只剩两条：①左邻 CJK 汉字的**全角** `！？`（`什么？`/`对的！`）；②全角 `？` 且左邻全角 `）`（`（已修正）？`）。两层同源不变：提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选、批量）共用 `_changed_evidence_fields`，错误码 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点在改题/写引用之前 ⇒ 拒绝零部分写入。
- **测试**：SQLite 白名单表负例补 3 条（`汉?`→`汉`、`正则表达式 汉? 可以匹配空串吗？`→删量词、`气温为 -5°C，是否低于零度？`→`…零度?` 换算）并翻转 1 条（`求 (5)! 的值。`→`求 (5)! 的值?`），正例替换为删全角 `？`（`气温为 -5°C，是否低于零度？`→`…零度`）；新增 `test_cjk_char_regex_quantifier_stem_rewrite_rejected`（validate/submit 拒且 `staged_count=0`、旧候选 accept 与 accept_edited 双拒且候选保持 pending、题干/答案/引用零写入；正例删全角 `？` 无引用可提交）；三处既有用例放行样本收窄为删全角 `？`/句号（Q116 用例的 `？`→`?` 换算样本改为删除）。真库新增 `test_no_citation_cjk_quantifier_rewrite_rejected_on_postgres`（专用 chunk 93156，先经带引用候选把答案 B→A 建立与题干匹配的来源）五形态：a) 提交拒；b) 旧候选 accept 拒且题干/答案/引用零写入；c) `accept_edited` 按终稿拒；d) 批量 accept 拒（`accepted_count=0`）；e) 删全角 `？` 候选无引用 accept 成功且 93156 保留（`citations_copied=0`、`removed=0`）；Q117/Q118/Q119 真库正例同步收窄。

门禁（L3）：后端全量 **814 passed / 23 skipped / 286 subtests**（较上轮 +2 项用例、子测试 281→286，真库车道注入专用隔离库）；`ruff check app tests ../scripts`、`compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**（与上轮持平，无前端改动）。

完整判定待审计复核；「ASCII `?`/`!` 一律保留、可忽略句读只剩全角两条例外」的口径为施工方按审计方向划定，供审计方复核。

### 3.64 第二十四轮独立审计：Q120 整改复核（2026-10-04）

详见 [AiFoundationTwentyFourthAuditReport.md](AiFoundationTwentyFourthAuditReport.md)。Q120 指定 `汉?`→`汉` 反例已被正确拒绝，提交、旧候选普通接受、编辑后接受与批量拒绝用例均通过。新增 Q121（P1）：`_typography_shape()` 不区分排版与被考察的字面量，引号内“好。”→“好”、“好？”→“好”、“a b”→“ab”、全角“Ａ”→“A”均被误判为纯排版。专用 PostgreSQL 复现句号路径：先建支持“好。”、答案 A=2 的正式来源，再无引用提交 `format_fix` 删除 `。`，候选 `staged_count=1`、普通审批成功，答案 2 和旧来源仍保留。**AC-AI-32 与 P5 整体仍不签收**。需重新审定无引用题干改写的授权边界，默认要求有效 citation；无原文场景由管理员手工处理。真实模型与真实 Agent 外部证据边界不变。独立门禁：专用真库全量 **814 passed / 23 skipped / 286 subtests**、前端 **102 passed**，Ruff/compileall/vue-tsc 通过，Alembic `042`。

### 3.65 第二十四轮整改：Q121（2026-10-04）

按审计首选方向「对 `content` 的任何无引用改写默认要求有效 citation；无原文场景由管理员在题目编辑页人工处理」落地：**整体移除排版豁免机制**——`ai_audit._typography_shape()`/`_is_typography_only()`/`_expression_context()`/`_nearest_non_space()`/`_fold_width()`/`_is_cjk()`/`_ascii_alnum()` 及 Q117～Q120 建立的全部白名单常量（`_CJK_RANGES`/`_WIDTH_FOLD`/`_IGNORABLE_ALWAYS`/`_IGNORABLE_IF_SENTENCE`/`_EXPRESSION_NEIGHBORS`）随判定通道删除；`_changed_evidence_fields()` 简化为「`content` 任何改变即证据变更」。无引用候选可修改的只剩 `tags`（Q113 非事实字段语义保留）；无原文题库的纯排版需求由管理员在题目编辑页（`frontend/src/pages/admin/Questions.vue`「编辑题目」对话框）人工处理兜底。无新迁移（head 保持 `042`）。

- **Q121（P1）排版豁免机制整体移除**——引号内的 `好。`→`好`、`好？`→`好`、`a b`→`ab`、全角 `Ａ`→`A` 都是**被考察字面量**，字符邻居无法证明句读/空白/宽度差异不属于字符串、正则、代码、公式或引用文本（第二十四轮审计在专用 PostgreSQL 复现句号路径：无引用 `format_fix` 提交与审批成功后仍继承答案 2 与支持 `好。` 的正式来源）。`content` 从此与 `answer`/`explanation`/`options` 同等纳入同源证据判定：任何改写都要求候选携带有效 citation，否则 `CITATION_REQUIRED_FOR_EVIDENCE`。两层同源不变：提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选、批量 SAVEPOINT）共用 `_changed_evidence_fields`，检查点保持改题/写引用之前 ⇒ 拒绝零部分写入。
- **测试**：SQLite 删除白名单表用例（判定通道已无纯函数可测，审计要求的「纯函数反例」**适配为端到端用例**供审计复核）：`test_ai_review.py` 新增 `test_literal_stem_rewrites_require_citations_zero_write`（四字面量对：句号/问号/空白/全角宽度，validate/submit 拒且 `staged_count=0`、旧候选 accept 与 `accept_edited` 双拒且保持 pending、批量 SAVEPOINT 隔离（合法项 `accepted_count=1` 与失败项 `failed=1` 并存）、题干/答案/引用零写入、带 citation 正例 `can_submit`）；minus/factorial/regex/CJK 四个既有用例的「白名单放行」正例全部翻转为拒绝。`test_ai_mcp_audit.py` 无引用候选取材改为 `tags` 载荷。真库：新增 `test_no_citation_literal_stem_rewrite_rejected_on_postgres`（专用 chunk 93157，先经带引用候选把答案改为 A 并建立支持 `好。` 的正式来源）五形态：a) 提交拒（`staged_count=0`）；b) 旧候选 accept 拒且题干/答案/引用零写入（引用仍 93157）；c) `tags` 候选 + `accept_edited` 改 content 拒；d) 批量 accept 拒（`accepted_count=0`）；e) 携带 93157 引用的同一改写 `staged_count=1`（正例对照）。Q113/Q115/stem/minus/factorial/regex/CJK 七个既有真库用例的「排版变换放行」步骤全部翻转为提交拒绝或改 `tags` 载荷；`test_ai_mcp_audit_live.py` 两处候选改 `tags`。

门禁（L3）：真库双车道 **38 passed / 8 subtests**；`tests/ai` 全量 **570 passed / 158 subtests**（1 条 embedding DNS 环境用例受 WSL 网络波动影响失败，与 Q121 无关）；后端全量 **814 passed / 23 skipped / 255 subtests**（子测试数 286→255 因白名单表用例删除；1 failed 仍为该环境项）；`ruff check app tests ../scripts` 与 `compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**。无新迁移（head 保持 `042`）。

审计要求的「纯函数反例」在机制整体移除后没有对应纯函数可测，改为提交、旧候选普通接受、编辑后接受、批量接受四路径的端到端拒绝与零部分写入回归，供审计方复核该适配。

完整判定待审计复核；「`content` 任何无引用改写一律要求 citation、无引用候选只剩 `tags`」的口径为施工方按审计首选方向落地，供审计方复核。

### 3.66 第二十五轮独立审计：Q121 关闭、Q122 新发现（2026-10-04）

Q121 排版豁免移除通过独立复核并关闭；新增 Q122（P2）：原文哈希仍折叠全角字面量，同版本刷新“Ａ”→“A”时哈希相同，`store_chunks()` 返回 `(0, 0)` 并保留旧正文。本轮无新 P1。隔离 PostgreSQL 全量 **815 passed / 23 skipped / 255 subtests**、前端 **102 passed**，Ruff/compileall/type-check 通过，Alembic `042`。 详见 [第二十五轮审计报告](AiFoundationTwentyFifthAuditReport.md)。

- **Q121 关闭归档**：原缺陷为引号内句读/空白/宽度可无引用改变被考察字面量并继承旧答案/来源；本次删除排版白名单、任何 `content` 实际变化都要求 citation，提交与审批共用判定。四类字面量回归通过；独立真库使用上一轮原始题“字符串“好。”有几个字符？”、答案 A=2 和正文哈希真实的 93157 来源，validate/submit、旧候选普通接受、tags 候选编辑后接受、批量接受均拒绝，题干/答案/正式引用行 ID 与摘录不变，失败候选保持 pending。无引用 tags 接受保留来源；改用“字符串“好”只有一个字符。”的 93152 引用，同时改题干与答案 B=1，普通审批成功并替换正式引用。问题记录从 FutureImprovements 待解决区移出，归档于本节与报告 §1。
- **Q122（P2）原文刷新遗漏**：`normalize_for_hash()` 仍将全角 ASCII 折叠，真实 `chunk_blocks()` 产生正文不同但哈希相同的“字符“Ａ”示例。”与“字符“A”示例。”；隔离库同版本同 ordinal/locator 刷新返回 `(0, 0)`，数据库保留旧全角正文。这是既存逻辑，最新 `source_extract` 改动只有注释；普通新版本上传不在复现范围。需修订 §6.3 的增量刷新与正文完整性哈希契约，补内容更新、向量刷新、旧引用审批拒绝与零部分写入证据。
- **验收映射**：AC-AI-24 与 AC-AI-32 的 Q121 指定子项通过；AC-AI-30/31 既有回归及本轮编辑后/批量拒绝取证通过；AC-AI-29 本轮只有组件回归，无浏览器点击验收；AC-AI-06 既有 locator 用例不变，§6.3 原文刷新存在 Q122。整体证据正确性暂不由 Q121 单项关闭推定通过，真实模型/Agent、R11-S3 外部验收边界不变。
- **检查与文件**：后端 `.venv/bin/python -m pytest -q`（清除代理、注入专用真库）、Ruff、compileall；前端 `npm run type-check`、`npm run test -- --run`；`alembic current`、`git diff --check`；Q121/Q122 一次性真库脚本结束后清理。施工记录中 DNS 环境失败本轮未复现，保留原记录。本轮新增报告，同步 DEVELOPMENT、本台账、AiMcpIntegration、FutureImprovements；业务代码与既有测试未修改。

### 3.67 第二十五轮整改：Q122（2026-10-04）

按审计首选方向「用落库正文的逐字哈希判断更新和引用时效，检索需要的宽度/空白规范化独立用途；旧候选提交时哈希不能回填成当前证据（沿用驳回重提流程）」落地；同步落实 §3 测试建议（匹配原文的审批正例补强）；无新迁移（head 保持 `042`）。

- **Q122（P2）正文哈希改逐字 SHA-256、刷新以正文逐字比较为准**：`source_extract.content_hash_of()` 删除 `_WIDTH_FOLD`/`_WHITESPACE_RUN`/`normalize_for_hash`，直接 `sha256(text)`（docstring 写明检索若需宽度/空白规范化必须独立实现并使用独立哈希）；`source_documents.store_chunks()` 更新判定改为 `row.content != chunk.content` 逐字比较——正文变了（哪怕只差一个全/半角）整行换新（正文+哈希+locator+char_count，**chunk ID 保持不动**，引用挂在 ID 上），正文相同零写（**哈希口径升级的行也不回填**——"旧候选提交时快照"不得被改写成当前证据，旧候选引用新正文走驳回重提流程），正文不变仅 locator 变化仍只补定位。引用时效（`AiProposalCitation.chunk_content_hash` 与 chunk 行在锁内比对）随新哈希自然拦截宽度刷新。
- **测试**：SQLite `test_source_extract.py::test_hash_is_literal_any_whitespace_or_width_change_counts`（原 `test_hash_ignores_whitespace_and_fullwidth_forms` 的"宽度等价"契约翻转为"任何宽度/空白差异都换哈希"，含 sha256 直接背书与空串）；真库新增 `ChunkRefreshLiteralHashLiveTests` 两用例——①全角首存 `(1,0)` → 同正文零写 `(0,0)` → 索引 `embedded=1` → 半角重存 `(1,0)` 且 chunk ID 稳定、哈希换新 → 重跑索引向量重算；②旧口径哈希行正文不变时零写不回填（历史哈希原样保留），正文一变整行换新。真库引用时效新增 `test_citation_stale_after_width_only_refresh_on_postgres`（提交后原文仅宽度刷新并按逐字哈希重算 → 普通 accept `CITATION_STALE`、候选保持 pending、题干不变、零正式引用）；按审计 §3 建议补强 `test_no_citation_literal_stem_rewrite_rejected_on_postgres` 的 e) 正例：引用匹配新字面量的 93158 原文（`字符串“好”只有一个字符。`）并同时修改题干与答案，断言提交暂存、审批通过后题干/答案/正式引用摘录一致更新（旧版仅断言 `staged_count=1`，证明不了引用支撑新内容）。

门禁（L3）：后端全量 **818 passed / 23 skipped / 255 subtests**（较上轮 +3 项用例，真库车道注入专用隔离库）；`ruff check app tests ../scripts`、`compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**（与上轮持平，无前端改动）；`alembic heads` 保持 `042`。

完整判定待审计复核；「正文完整性哈希逐字、检索规范化独立」的口径为施工方按审计首选方向落地，供审计方复核。

### 3.68 第二十六轮独立审计：Q122 指定路径通过，新增 Q123（2026-10-05）

Q122 正文刷新、chunk ID 保持、向量重算及新口径引用失效的指定路径通过；新增 Q123（P1）：旧规范化哈希与新正文逐字哈希可确定性同值，普通/编辑后/批量审批均漏判 `CITATION_STALE`。隔离 PostgreSQL 全量 **818 passed / 23 skipped / 255 subtests**、前端 **102 passed**，Ruff/compileall/type-check 通过，Alembic `042`。 详见 [第二十六轮审计报告](AiFoundationTwentySixthAuditReport.md)。

- **Q122 指定问题关闭归档**：原问题为宽度等价哈希导致同版本刷新零写入、旧正文保留；本次落库正文逐字 SHA-256 与正文逐字比较已修复，新真库刷新/向量/ID 回归通过。Q121 匹配 93158 原文的审批正例亦通过。本轮独立保存原文由“Ａ”变“A”，返回 `(1, 0)`、正文与 ID 核对正确；同正文重存 `(0, 0)`。从逐字快照初始化的引用在刷新后被 `CITATION_STALE` 拒绝，候选 pending、题目答案不变、无正式引用。Q122 关闭记录移至本节与报告 §1；哈希升级引用时效残余由 Q123 跟踪。
- **Q123（P1）真实旧摘要跨口径同值**：旧规范化 SHA-256 折叠宽度/空白，恰与规范化后新正文的逐字 SHA-256 同值（非密码学碰撞）。同文不回填旧 hash、提交复制 `chunk_row.content_hash`、审批只比裸摘要三者相连：升级后新提交候选也能继承旧摘要。独立真库以“请判断下方示例的字符宽度。示例:Ａ。”→同文 ASCII `A` 复现：当前服务暂存改答案 A，真实保存刷新正文后快照摘要仍同值，普通接受、编辑后接受、批量接受均成功，答案 A 与 1 条正式引用落库。摘录覆盖未改变的完整句子，逐字存真检查不拦该变化。需区分算法身份/正文版本，当前新提交取可信逐字快照，不能证明原文一致的旧快照拒绝重提；仅升级当前 chunk 裸摘要而不处理旧候选仍不闭环。
- **验收映射**：§6.3 正文刷新指定路径通过，AC-AI-06 既有 locator 维持；AC-AI-24 的无引用 Q121 防线不退化，但引用快照继承旧摘要待修；AC-AI-30/31 既有回归通过，Q123 错误单项判定在批量中同样接受；**AC-AI-32 完整引用时效不通过**。AC-AI-29 本轮只有前端组件回归，未重跑实际浏览器；真实模型/Agent、R11-S3 发布边界不变。
- **检查与文件**：后端 pytest 清除代理并注入专用真库，Ruff、compileall、前端 type-check/Vitest、只读 Alembic current、`git diff --check`；一次性真库四组夹具结束后清理。新增报告并同步 DEVELOPMENT、本台账、AiMcpIntegration、FutureImprovements；未修改业务代码或既有测试。

### 3.69 第二十六轮整改：Q123（2026-10-05）

按审计 §2.3 验收标准落地「引用快照带算法身份 + 新提交从实际正文现场取可信逐字快照 + 旧口径快照显式拒绝重提」；新增迁移 `043`（head 前进到 `043`）。

- **Q123（P1）引用快照算法身份与跨口径同值拦截**：新增 `source_extract.LITERAL_HASH_ALGO = "literal-sha256-v1"` 作为逐字哈希的算法身份（未来再改口径递增版本号，旧快照自然失效）；`AiProposalCitation` 新增 `chunk_content_hash_algo`（迁移 043，nullable，旧行 NULL = 口径不可证明，不回填）。提交侧 `ai_audit.submit_proposals` 不再复制 `chunk_row.content_hash`，改为对 `chunk_row.content` 现场 `content_hash_of()` 取逐字哈希并连同算法身份落库——chunk 行仍是历史口径的行也不会被继承。审批侧 `ai_review._ensure_citations_current` 改三段判定：`chunk_content_hash` 为 NULL → `CITATION_HASH_MISSING`；算法身份 ≠ 逐字 → **`CITATION_HASH_LEGACY`**（显式拒绝不可证旧快照，走驳回重提，**不落终态、不改写快照**）；再以 `content_hash_of(chunk.content)` 锁内重算比对 → `CITATION_STALE`。审批**不读** chunk 行可能仍是历史口径的 `content_hash`（否则反向误杀），也不回填旧行。
- **测试**：`fixtures.legacy_folded_hash()` 复刻真实旧算法（宽度 U+FF01–FF5E 折叠 + 空白折叠），供回归构造历史候选快照。SQLite：`test_citation_records_submit_time_literal_snapshot`（提交现场取逐字哈希 + 算法身份）、`test_legacy_folded_snapshot_refused_even_on_cross_algo_collision`（旧摘要与逐字摘要同值时仍拒、零部分写入）、`test_legacy_folded_snapshot_refused_on_edited_and_batch`（编辑后/批量同拒）、`test_fresh_submit_takes_literal_snapshot_from_legacy_chunk`（未刷新旧行不继承弱快照、正文未变正常接受）。真库：`test_q123_legacy_folded_snapshot_refused_on_all_paths_on_postgres`（`store_chunks()` 真实刷新后旧快照与新逐字摘要同值，普通/编辑后/批量三路径 `CITATION_HASH_LEGACY`、候选 pending、零正式引用）、`test_q123_fresh_submit_literal_snapshot_from_legacy_row_on_postgres`（旧行新提交正常接受）；`test_source_documents_live.py` 旧摘要占位改为真实旧摘要并断言跨口径同值。

门禁（L3）：后端全量 **823 passed / 23 skipped / 255 subtests**（较上轮 +5 项用例，真库车道注入专用隔离库）；`ruff check app tests ../scripts`、`compileall -q app tests` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**（无前端改动）；`alembic current` 为 `043 (head)`。

完整判定待审计复核；「快照须带算法身份、旧口径快照一律驳回重提、不回填」的口径为施工方按审计 §2.3 首选方向落地，供审计方复核。
### 3.70 AI 审核页可用性修复：完整题目上下文 + 决策文案（2026-10-12）

> 来源：项目所有者在本机隔离环境（`epcs-ai-test` + 试用后端 `127.0.0.1:8010`）实测 AI 审核页时提出的两处可用性问题；判定权在审计方。范围：前端 `AdminAiReview.vue` 与其组件用例，**不涉后端、不涉迁移**（head 保持 `042`）。

- **Q127 题目详情显示不完全**：详情弹窗原按 `after_payload` 的键生成 diff 行，`question_current` 只被用来填「当前值」，因此候选只改一个字段时（如仅 `answer`）审阅者看不到题干、选项、解析与标签，无法判断改动是否正确——与 `AC-AI-29`「查看 diff、引用并决策」的意图不符。**修**：新增「题目当前内容」区块，固定渲染 `question_current` 全量字段（题型、标签、题干、选项并标注当前正确答案、当前答案、当前解析）；字段 diff 退为「本次候选的字段 diff」置于其下；题目已删除时显式提示；多选答案的 JSON 数组字符串（`["鲸鱼", "海豚"]`）与逗号分隔文本统一归一化为逐项可读形式（`鲸鱼、海豚`）。
- **Q128 审批表述不明确**：「按载荷接受」属开发术语（payload），且「接受」模式虽渲染可编辑输入框却**没有提交编辑的按钮**，与「编辑后接受」入口行为不一致。**修**：按钮改为「接受候选内容」/「保存编辑并接受」；「接受」模式字段只读（`canEditField`），编辑能力只保留在「编辑后接受」；弹窗内写明后果（接受 = 写入正式题库 + 落正式引用 + 失效统计缓存；驳回 = 仅关闭候选、题目不变）并说明「候选是 AI 提交的修改建议，尚未写入题库」；弹窗标题带候选 ID；批量按钮加 `title` 标注逐项独立处理。
- **门禁（前端）**：`pnpm run type-check` 通过；`pnpm test -- --run` **107 passed / 7 files**（较上轮 102 项 +5：完整上下文渲染、多选答案解析、决策文案、接受/编辑模式只读差异、题目缺失提示）。未改后端，故 `pytest`/`ruff`/`compileall` 车道与 `042` head 均不变。

### 3.71 审核页原文定位可读化 + 预览围绕摘录（2026-10-12）

> 来源：项目所有者在隔离环境实测审核页时指出「原文定位显示不完全、存在被折叠部位」；判定权在审计方。范围：前端 `AdminAiReview.vue`、后端 `ai_review._chunk_preview()` 与两侧用例；无新迁移（head 保持 `042`）。

- **Q129 原文定位显示不完全**：两处引用表（候选暂存引用、题目正式引用）的「定位」列原样 `JSON.stringify` locator——docx 的多 span locator（含 `heading_level`）会撑出十几行 JSON，整列被折叠成 JSON 墙；「原文预览」固定取 `content[:200]` 头部截断并配 `show-overflow-tooltip` 单行省略号，**摘录落在 chunk 后段时预览里根本没有被引用的那句话**，审阅者只能靠 hover 猜。**修**：
  - **后端**：新增 `_chunk_preview(content, excerpt)`——以摘录为中心取窗口（前 `60` / 后 `140` 字符，首尾被裁剪时补 `…`），保证摘录整体落在预览内；找不到摘录（如资料已重建）时退回头部截断、不猜。两处调用点同时切换。
  - **前端**：新增 `locatorText()` 输出可读定位——PDF「第 N 页」、DOCX「第 a–b 块（含 N 个表格单元格，M 个标题）」；按 `source_extract` 的索引口径换算（`block`/`row`/`column` 是 0 基 → +1，`page`/`table` 是 1 基原样），并兼容只有 `page`、没有 `kind` 的旧 locator。
  - **前端**：预览改为多行换行展示 + `<mark>` 高亮摘录（预览与摘录都先转义再定位，不用裸 `v-html`）；预览不含摘录时显示「摘录不在预览范围内」；弹窗宽度 760 → 960px。
- **门禁**：后端 `ruff check app tests ../scripts`、`compileall -q app` 通过，`pytest`（注入隔离库）**814 passed / 23 skipped / 266 subtests**；前端 `pnpm run type-check` 通过，`pnpm test -- --run` **110 passed / 7 files**（+3：定位可读化、PDF/旧 locator 兼容、预览高亮与缺失提示）。无新迁移（head 保持 `042`）。
  - 门禁环境说明：本次全量 `pytest` 需显式提供 `DATABASE_URL`/`SECRET_KEY`/`ADMIN_PASSWORD`，且 `DATABASE_URL` 必须**不等于**测试库（`test_ai_test_env_live.py` 正在断言这一点）。另：隔离库里存有本次实测的试用数据（bank 2 绑定的资料版本无向量），会让 `test_ai_search_live.py` 的 profile 启用因覆盖不全而失败——临时解绑该资料后该项通过（20 passed），与本次代码改动无关。

### 3.72 解析生成实测 + 实测发现登记（2026-10-12）

> 由子代理作为真实 Agent 本体驱动 MCP 完成；判定权在审计方。**不涉代码改动**（本次只补文档与证据）。

- **`generate_explanation` 能力实测打通**（此前从未被真实执行过）：Agent 自主完成
  `start_bank_audit` → `get_audit_page` → `search_bank_sources` / `read_source_chunks` →
  `validate_question_candidate` → `submit_audit_proposals` → `finish_bank_audit`，为 bank 2 的 3 道题
  各产出一条**带原文引用**的解析候选：`#123` Q6（首都）引用 chunk 2、`#124` Q7（沸点）引用 chunk 3、
  `#125` Q8（海龟）引用 chunk 4，三条均为 `pending`（待人工审批；审批后题目即有解析）。
  服务端旁证：MCP 审计 `validate_question_candidate` 19 次 ok、`submit_audit_proposals` 4 次 ok，
  运行 124/125 均正常收尾。**结论**：该能力对有原文题库真实可用，此前题目无解析的原因是
  **没有任何候选包含 `explanation` 字段**（10 条候选只有 `format_fix` / `answer_fix`），
  解析不会在接受时自动生成，须由 Agent 显式提交该 kind。
- **实测发现登记**：三条未解决问题已按 `AGENTS.md` §8 记入
  [`FutureImprovements.md`](./FutureImprovements.md)——**Q124**（`OPTIONS_EMPTY` 对所有选择题恒定误报，
  根因是规则层要求 `dict` 而 `questions.options` 实际为 `list`）、**Q125**（引用相关性未被校验，
  张冠李戴的逐字摘录可为任意事实修改背书；P1）、**Q126**（候选/提交契约不自描述，Agent 只能试错拼出）。
- **附带澄清（非缺陷）**：分块为**有意重叠**设计——`CHUNK_TARGET_CHARS=1000` /
  `CHUNK_OVERLAP_CHARS=150`，与 §6.3「相邻块重叠约 150 个字符」一致；实测资料仅 152 字，故各 chunk
  因小标题强制切块且长度远小于目标值，看起来"内容重复"。**不作为问题登记**。
- **门禁**：本次仅文档改动，未改代码，前端/后端门禁与 `042` head 保持不变（最近一次全量：
  后端 814 passed / 23 skipped / 266 subtests；前端 114 passed / 8 files）。
- **环境事件（已修复，如实记录）**：施工期间 WSL 发生一次**非正常重启**，把 Q130 的提交对象
  （`95ee607`）及其 4 个文件对象截断为 0 字节——`git fsck` 报 `bad object HEAD`，索引 cache-tree
  指向损坏对象。**工作区文件完整**（截断只发生在 git 对象层），修复过程：删除 12 个 0 字节对象 →
  分支 `git update-ref` 回退到上一个好提交 `9723834` → 重建索引与 reflog。修复后 `git fsck`
  **无输出**，`9723834` 及之前的提交**未受影响**，Q130 以同一内容重新提交。**结论**：该事件属
  环境故障，不改变任何验收判定；但说明本机 WSL 在长任务期间存在非正常重启风险。

### 3.73 AI 解析的来源标记与证据回填（2026-10-13，迁移 043）

> 需求来源：所有者要求「AI 生成的解析要有 `[AI生成]` 标识」，并明确**所有页面（含学生端）**可见。范围：迁移 `043` + 后端写入/快照/响应模型 + 前端 9 处展示 + 两侧用例。判定权在审计方。

**新增迁移 `043`（head `042` → `043`）**。需求来源：所有者要求「AI 生成的解析要有 `[AI生成]` 标识」，并明确**所有页面（含学生端）**都要显示。

- **数据模型**：新增 `questions.explanation_origin`（`'ai'` / `'human'` / NULL）与只读输出字段 `QuestionOut.explanation_origin`（加在 `QuestionOut` 而非 `QuestionCreate`，客户端不能自行声明来源）。
- **写入语义**：
  - AI 候选经审批写入解析 → `'ai'`（`ai_review._apply_to_question`，**仅当 `explanation` 出现在候选 after 里**时才打标）；
  - 管理员新建 / 编辑 / 导入题目、知识补充被采纳 → `'human'`；解析被清空 → NULL。
  - `PUT /questions/{id}` 是**全量提交**，因此更新时按「解析正文是否真的变化」判定——解析原样回传不会把 `ai` 误刷成 `human`。
- **历史数据（证据回填）**：043 带一次回填——已接受且 `after_payload.explanation` 与当前题目解析**逐字一致**的 `generate_explanation` / `revise_explanation` 候选，回填 `'ai'`；没有这条证据的历史数据保持 NULL（不猜来源）。
- **快照一致性**：考试提交详情、练习记录详情读的是**不可变快照**，因此 `_snapshot_question`、练习快照（`analysis` 落库处）、`QuestionResult` / `QuestionDetail` / `PracticeAnswerResult` 三个响应模型都带上 `explanation_origin` —— 标记与快照里的解析文本同源，**不回查实时题目**（历史快照未改写，只是新写入的带该字段）。生成题库时克隆题目也保留该字段。
- **前端**：新增共用组件 `AiOriginTag.vue`（仅 `origin === 'ai'` 时渲染 `[AI生成]`，人工与历史数据不占位），接入 **9 处**解析展示：练习、考试、背题、练习记录、错题重做、复习弹窗、管理端题目列表、管理端查看弹窗、知识补充页。
- **门禁**：后端 `ruff` / `compileall` 通过，`pytest`（隔离库）**823 passed / 23 skipped / 266 subtests**；前端 `pnpm run type-check` 通过、`pnpm test -- --run` **119 passed / 9 files**（+3 标签组件用例、+2 管理端用例、+9 后端来源语义用例）。迁移 `042 → 043` 升级与 `043 → 042` 降级均通过，**head 现为 `043`**。

- **门禁环境说明（重要，供后续复用）**：全量 `pytest` 必须在**只含测试夹具**的隔离库上跑——`tests/ai/test_ai_review_live.py` 的多处断言是**全库计数**（`db.query(QuestionSourceCitation).count() == 0`、`len(rows) == 1`），而本机隔离库同时存有本次实测的真实数据（审批 3 条 AI 解析候选后落的 3 行正式引用）。首次复跑因此出现 8 项该模块失败；逐条核对断言与行数后确认与本次代码改动无关（另有 1 项 `test_practice_sessions.py` 失败确由本次改动引起——假 `question` 对象缺新字段，已同步修正）。把该 3 行引用**临时挪走**后复跑取得 {BE_GATE}，随后已还原。

### 3.74 上游与本地未提交工作合并（2026-10-13）

**环境范围确认（2026-10-13，所有者说明）**：上游隔离库用于实机测试 Agent 生成题目解析，相关 AI 改动尚未融入生产环境。本地 Q131 也仅记录隔离测试库迁移履历差异，不是生产故障，不阻断本次代码提交；后续测试前仍须处理该库履历或建立新隔离库。

当前功能分支已快进至 `origin/feature/ai-foundation@57ac2b3`，合入上游 10 个提交并恢复本地未提交改动。三处文档冲突已合并，双方功能与审计记录均保留；合并后的代码与文档纳入本次提交。迁移单链为 `042 → 043`（解析来源）`→ 044`（本地引用算法身份），本地合并前引用算法迁移编号 `043` 已改为 `044`。 详见 [2026-10-13 上游合并记录](AiFoundationUpstreamMerge20261013.md)。

- **保全**：23 个原修改/未跟踪文件已备份到 `/tmp/eps-upstream-merge-20261013-mx_cl9wi/`；stash 对象 `3350462bed7efd0c1fe154997560268f91fa3421` 保留。原未重叠文件及六份审计报告保留，业务服务/测试的自动合并和三处文档冲突已处理。
- **编号**：上游实测 Q118/Q119/Q120→Q124/Q125/Q126；审核上下文/决策/定位/题目展示 Q121～Q124→Q127～Q130。原本地 Q118～Q123 保持；上游进度四节改为 §3.70～§3.73，交叉引用同步。模型/服务的引用算法迁移注释改为 044；旧施工记录中 043 是合并前的历史结果，不改写。
- **门禁**：后端 `.venv/bin/ruff check app tests ../scripts`、`.venv/bin/python -m compileall -q app tests`；前端 `npm run type-check`；静态 `alembic heads` 唯一 `044 (head)`；冲突标记、重复编号及 `git diff --check` 通过。未执行本轮功能回归、迁移升降级或浏览器验收。
- **Q131 与交接**：只读确认既有隔离库记录 `043`，有引用算法列但无解析来源列，属于旧本地修订与上游同号。代码修订图已解决，数据库履历需另行修复或使用新隔离库验证，不能直接 upgrade/stamp 掩盖。Q123 仍是整改待复核。
- **验收映射/文件**：AC-MERGE-01 上游最新提交进入 HEAD；02 本地内容与上游功能并存；03 单修订链与唯一文档编号；04 静态门禁及 Q131 交接记录。变更文件与检查细节见合并记录 §5/§6；相关 DEVELOPMENT、AiMcpIntegration、FutureImprovements、ExamPracticeSystem 同步。

### 3.75 Q124/Q125/Q126 整改：options 双形态规则、引用相关性最低判据、MCP 提交契约自描述（2026-10-21）

> 需求来源：第二十六轮审计实测登记的 Q124（P2）/Q125（P1）/Q126（P2），见 [`FutureImprovements.md`](./FutureImprovements.md) 对应条目的现象/诊断与整改记录。范围：`ai_audit`/`ai_review`/`mcp` 服务端三处 + MCP 工具 schema + 用例夹具与文档。判定权在审计方。

**按「消除误报、补最低防线、契约自描述」落地；无新迁移（head 保持 `044`）。**

- **Q124——`OPTIONS_EMPTY` 恒定误报（P2）**：`ai_audit.py` 新增 `_options_view()`（dict 形态键值原样；
  list 形态按下标映射为字母键 0→A、1→B…，26 之后 AA/AB…）与 `_list_answer_option_keys()`（list 形态
  答案按现网写入口径解析：字母键串 → JSON 数组选项文本 → 逗号/顿号分隔文本，文本忽略首尾空白与大小写），
  `rule_issues()` 两种形态跑同一套空键/空值/重复/答案检查；空键检查只对 dict 形态生效（list 的键是生成的
  字母），`TYPE_STRUCTURE_MISMATCH` 维持仅 dict 形态报告（整改前 list 根本读不出来，不扩大报告面）。
  「100 ℃」（数值与单位间空格）**有意不收编**为规则——中文语境数字与单位/汉字间的单空格是常见合法排版，
  机械化规则区分不了「100 ℃」与「第 1 题」，新增 SPACE 类规则会重新扩大误报面；补钉住现状的用例并在此
  记录决策。新增规则用例 4 项（齐全 list 零报告、空选项按 `options.B` 定位、空白选项按 `options.A` 报
  `WHITESPACE_EDGE`、list 形态内容重复不漏报）。
- **Q125——引用相关性最低判据（P1）**：新增共享判定 `citation_relevance_issue()`（提交侧
  `_validate_item` 与审批侧 `_ensure_citations_current` 共用，与 `_excerpt_issue` 同一共享模式）。
  主题文本 = 「应用 after 之后」的题目全文（题干+答案+解析+选项文本+标签，`evidence_subject_text()`，
  审批侧按最终载荷构造，`accept_edited` 用 edited_after，两层同源）；证据文本 = **摘录 ∪ chunk 正文**
  并集（保守：摘录只是正文的截取窗口，证据归属是整个 chunk）。判据机械且保守：NFKC+casefold 后 CJK
  连续段取字符 bigram、ASCII 字母数字段整段（长度 ≥2）作内容片段；**两侧片段完全零重叠**才判无关，返回
  新错误码 `CITATION_IRRELEVANT`；任一侧片段少于 3 个（`_RELEVANCE_MIN_FRAGMENTS=3`）不判定。比例带
  阈值被否决（重叠率对短文本方差极大，误伤面不可控）——本判据只拦「明显无关」的跨域张冠李戴，不判定
  语义支撑关系，逐字正确且同域弱相关的引用仍由人工审核把关。检查点在改题/写引用之前 ⇒ 零部分写入
  （候选保持 pending、题目与正式引用未动）。工具描述同步写入「引用只证明原文存在，不证明支持结论」。
  **复验补充（脚本一致性门控 + 英文虚词过滤）**：主题与全部证据文本分属不同书写系统（一方含 CJK、
  另一方完全不含，NFKC 后扫描）时跳过判定——跨脚本词面不可比（中文题干引用英文原文），同脚本场景
  （中×中、英×英）照常判定，拦截能力不变。同脚本英文另滤 `_RELEVANCE_EN_STOPWORDS` 虚词（the/is/of/
  and/to/in 等 33 个功能词，ASCII 片段命中即不计入内容片段）——虚词只连接句子结构、不承载内容证据，
  否则两侧共享一个 `the` 就会把无关引用误判为相关；中文侧不加停用词，双字 bigram 粒度天然稀释高频组合。
  新增用例 7 项（地理摘录×生物题提交拒绝零写入、反向在审批侧拒绝保持 pending 零写入、摘录与题干零重叠
  但 chunk 正文同域时放行、主题无片段跳过判定，另加跨脚本放行、英文无关拦截零写入、英文同域放行 3 项）。
- **Q126——MCP 提交契约自描述（P2）**：`submit_audit_proposals` 的 `inputSchema` 写入元素级契约——items
  必填 `question_id/kind/idempotency_key`（kind 全枚举）；citations 必填 `chunk_id`、`excerpt` 标注必填并
  列出四个错误码；candidate 必填 `base_question_hash+after` 并写明「必须嵌在 candidate 内部，放顶层无效」；
  after 白名单五字段 + `additionalProperties:false`；工具描述写明批次级顶层 error 对象与条目级
  `results[].status="rejected"` 的分工（行为未变，只补文档）。`options` 写入侧同时接受 dict 与 list：
  list 按下标映射为字母键参与校验，**落库保持提交形态**（不悄悄转 dict），读取侧恒返回题库存储形态
  （现网 list）——「读写形态不对称」按现网口径收口为「写入宽、读取窄」。`CITATION_REQUIRED_FOR_EVIDENCE`
  两处文案补写「无原文题库的 explanation 一律不可修改，纯空白修正同样被拒」。错误形态**不统一**为有意
  保留：批次级整体失败整批不落库必须用顶层 error 表达，条目级失败不影响其余条目、天然属于 `results[]`，
  两种形态对应两种失败粒度。新增 schema 自描述断言 6 项 + list 形态 options 写入→暂存→接受落库保持
  list 的端到端用例 2 项。
- **夹具调整说明（逐项，均因原夹具本身是张冠李戴形状或含检索词变化）**：SQLite 侧 chunk 102
  「电场强度与电势。」→「第二定律的另一种表述：合外力等于质量与加速度的乘积。」（与题目同域；不含检索词
  「牛顿」，避免改变 search 用例命中集合），3 处引用摘录随之换成「合外力等于质量与加速度的乘积。」；
  chunk 101 原地改写正文补「牛顿第二定律的另一表述：」前缀（保持「正文刷新→摘录替换」场景）。真库车道
  （`test_ai_review_live.py`，静态修改、本环境未执行）：93151 两处重写正文同上补前缀；93152 正文与 2 处
  摘录改为第二定律另一表述；Q123 两处用例提交前把题干改为与 93159 同域的「请判断下方示例的字符宽度。」
  （原默认牛顿题干与该引用零词面重叠，会被新判据在提交侧先拒，而用例针对的是旧口径快照）。
- **门禁（实测）**：后端 `pytest -q` **750 passed / 135 skipped / 210 subtests**（基线 731 + 新增 19）；
  `.venv/bin/ruff check app tests ../scripts` 通过；`.venv/bin/python -m compileall -q app tests` rc 0；
  `.venv/bin/alembic heads` 唯一 `044 (head)`。前端无改动。真库车道（`AI_TEST_DATABASE_URL`）本环境未执行，
  上述真库用例为静态修改。
- 完整判定待审计方复核。

### 3.76 MCP 仿真题库端到端实测：Q124/Q125/Q126 真链路复核与新发现（2026-10-21）

**目的**：Q124～Q126 的修复此前只有 SQLite 用例与静态检查背书，缺一次「真实 HTTP + 真实 Agent」的链路验证。本节记录用**独立仿真库**自造题库与参考文档、由外部 Agent 仅凭端点与令牌走完审计闭环的实测。

**环境**（不触碰 Q131 旧库与生产）：
- 新建库 `exam_system_sim`（隔离 pgvector 容器 `127.0.0.1:55436` 内新库，`upgrade head` → `044`）；
- 4 份 DOCX（物理/生物/地理各 3～4 段、英文阅读 2 段）经 `create_document_with_version` + extract 任务走**真实抽取管线**，产出 13 个 chunk；`AI_EMBEDDING_ENABLED=false`（无向量）；
- 1 个题库、4 道题（3 道选择题 `options` 均为题库现网 **list** 形态；1 道判断题），其中 Q1/Q2/Q4 答案有错、Q3 完全正确；
- 令牌 scope `proposals:write`；隔离 uvicorn `127.0.0.1:8123`（`MCP_ENABLED=true`、`AI_SOURCE_ENABLED=true`）。

**结果**（验收方独立复核 DB，不采信 Agent 自报）：
- **Q124**：页面 4 题 `rule_issues` 全为空、`suspected_count=0` —— 含 list options 完整的 Q3 不再误报 `OPTIONS_EMPTY`，真链路确认修复。
- **Q125**：跨域引用（地理 chunk 给生物题背书、摘录**逐字真实存在**）在 `validate` 阶段 `can_submit=false`、`submit` 阶段 `rejected` + `CITATION_IRRELEVANT`，`staged_count=0`，暂存区零污染；同域中文引用正常暂存。
- **跨语言**：中文题干 + 中文选项引用**英文** chunk 成功暂存（脚本门控生效），证明跨脚本不再被误杀。
- **Q126**：Agent 32 次调用**零 `INVALID_INPUT`**，全部参数由 `inputSchema` 一次推导到位；协议层拒绝 3 次均为业务/状态语义（`CITATION_IRRELEVANT`/`INVALID_CURSOR`/`RUN_CLOSED`）。
- **无 embedding 路径**：`source_status=ready`（无 active profile 时 ready 资料全部可检索）；`hybrid` 返回 `degraded=true`/`EMBEDDING_PROFILE_MISSING` 并降级 keyword；`semantic` 返回结构化 `unavailable`。**跨语言检索盲区**：中文查询英文块返回 0 条，须改英文关键词（已登记 Q134）。
- **落库完整性**：3 条暂存候选的 `chunk_content_hash`（`literal-sha256-v1`）与 chunk 正文逐一比对一致、摘录逐字命中；题目答案保持原值、正式引用表 0 行（未审批）；被拒负向项 0 行、0 引用。
- **协议行为**：`resume_key` 幂等、游标确认制（重传 `redelivered=true`、确认水位不前进）、倒退 `INVALID_CURSOR`、结束后取页 `RUN_CLOSED`、`finish` 重放 `replayed=true`。

**新发现**：工具契约自描述仍有 15 条歧义（登记 **Q133**），无 embedding 时跨语言检索盲区（登记 **Q134**）。两者均为待办，本轮未改代码。

**复现要点**：容器内 `CREATE DATABASE exam_system_sim` → 该库 `alembic upgrade head` → 以 `AI_SOURCE_ENABLED=true / MCP_ENABLED=true / AI_EMBEDDING_ENABLED=false` 拉起 uvicorn → 经服务层建资料/题库/绑定/令牌 → Agent 走 MCP。证据见 [仿真实测报告](AiFoundationMcpSimulation20261021.md)（含 32 次调用流水与 Agent 视角的歧义清单）。

**同日第二轮：无 embedding 的解析生成与审批落库**（详见报告「附」节）：
- 新增题库 `bank_id=3`（题 9 无解析、题 10 解析错误且 `origin='human'`），复用同一批资料；**不建任何 embedding profile**。
- Agent 提交 `generate_explanation`（题 9，引用 chunk 3/4）与 `revise_explanation`（题 10，引用 chunk 7），`run_id=3` 收尾；无引用解析负向验证被拒（`CITATION_REQUIRED_FOR_EVIDENCE` + `SOURCE_CITATION_REQUIRED`，`staged_count=0`）。
- 验收方审批：两条 `accepted`；`explanation_origin` 题 9 `null→ai`、题 10 `human→ai`；正式引用 3 条，摘录逐字命中。独立复现「无引用解析必被拒」同样通过（零写入、题目解析未动）。
- 能力矩阵在无 embedding 下 `generate_explanation` / `revise_explanation` 均为 true；`hybrid` 降级 `degraded=true`，`semantic` 结构化 `unavailable`；同义查询「乌龟 龟鳖目」0 命中。
- **结论**：无 embedding **不影响**解析生成链路的可用性，代价是检索质量（同义/跨语言）与部分响应契约一致性。本轮新增契约缺陷（`citations.items.required` 缺 `excerpt`）已并入 **Q133「第二轮补充」**；本轮未改代码。

### 3.77 Q133 契约收口：schema 共用、检索信封统一、summary 回显（2026-10-21）

**来源**：§3.76 两轮仿真实测登记的 Q133（工具契约自描述缺口）。

- **候选契约共用**：`app/api/mcp.py` 新增 `_KIND_SCHEMA` / `_AFTER_SCHEMA` / `_CANDIDATE_SCHEMA` /
  `_CITATION_ITEM_SCHEMA` / `_CITATIONS_SCHEMA`，`validate_question_candidate` 与
  `submit_audit_proposals` **引用同一份**对象（测试 `assertIs` 钉住同一性），validate 不再是空壳；
  `citations.items.required` 补 `excerpt`，省略号规则明确为单个 `…`（U+2026）仅首/尾、不支持 `...`。
- **语义澄清**：`answer` 形态、`kind` 边界、`suspected_issue` 不传 candidate、`after` 允许部分载荷
  （`minProperties: 1`）、`limit ≤ page_size`（`INVALID_PAGE_SIZE`）、`rule_issues` 同名不同域、
  `can_batch_accept` 只是提示。
- **`summary` 回显**：`ai_audit._run_view()` 增加 `summary`，start/status/finish 原样回显。
- **检索信封统一**：三个 `unavailable` 分支改为与成功同一套字段（`bank_id`/`mode`/`requested_mode`/
  `degraded`/`degraded_reason`/`source_status`/三段耗时/`results`），`unavailable` 只作附加字段；
  未知 `mode` 报结构化 `INVALID_INPUT`。工具描述补英文关键词检索指引（Q134 提示层缓解，Q134 仍打开）。
- **幂等键作用域**：批次键/条目键描述补「独立命名空间」与「同键重放原样返回首次结果、不处理新增条目」。
- **用例**：新增 14 项（`Q133ContractSelfDescriptionTests` 11 + 检索信封/未知 mode 3），既有 finish
  用例补 `summary` 回显断言。
- **门禁（实测）**：后端 `pytest -q` **764 passed / 135 skipped / 210 subtests**（基线 750 + 14）；
  `ruff` / `compileall` 通过；`alembic heads` 唯一 `044 (head)`；前端无改动（Vitest 129 passed）。
  无新迁移。完整判定待审计方复核。

### 3.78 主线合并与上线测试准入独立审查（2026-10-22）

复核候选 `feature/ai-foundation@4cc3f23`（与 origin 一致）。独立新 pgvector 库迁移到 044，后端全量 **876 passed / 23 skipped / 255 subtests**、主系统 PostgreSQL 集成 **15 tests OK**、前端 **129 passed** 与 type-check/build 通过、Chromium 既有 smoke **2 passed**。**暂不放行按现有生产 Compose 合入主线上线测试；可以继续独立预发布验证。** 详见 [主线合并与上线测试准入审查](AiFoundationMainlineReadinessReview20261022.md)。

- **Q123 与新增进展**：现场逐字快照/算法身份/旧快照拒绝、options 双形态规则、引用最低相关性及 Q133 schema/信封等既有用例通过，本轮包含 AI PostgreSQL 车道，较默认 764/135 多执行 112 项。不能由规则/提交通过推导正式题目消费正确。
- **P1 准入阻断**：Q135（P1）：生产 Compose 仍为原版 Alpine PostgreSQL，AI 全关仍在迁移 032 缺 vector 失败；Q136（P1）：AI 正式写入未转换字母答案/dict 选项，独立复现正确答案判错与题目 GET 500；Q137/Q138（P2）：host CI 共享固定容器/端口，以及未显式启用 AI 真库车道。 Q135 在独立原版 Alpine 库先建 030 schema，AI 三开关全 false 升级在 032 报 `extension "vector" is not available`，事务回滚仍 030；是既有镜像接线前置未完成。Q136 真库两组均 validate=true/staged=1/accepted：list 选项+字母 A 原样写入，学生北京判 false；dict 选项原样写入，实际题目 ASGI GET 500。
- **CI 与发布证据**：Q137 为静态确认的共享 host 并发条件风险，未在真实 runner 故障注入；Q138 workflow 无 AI_TEST_DATABASE_URL 且迁移晚于 pytest，需要独立、先迁移后测的 AI 真库门禁。已有两条 Chromium smoke 只有未登录跳转/时区，不覆盖核心业务。工作区唯一 manifest/service 报告绑定 4b49a99，非 4cc3f23；真实副本恢复、容量、签字仍按新候选补证，生产当前 revision 本轮未读。
- **环境与边界**：本轮另建 `epcs-ai-review-20261022`（55438，AI/CI 新库）及 `epcs-ai-review-alpine-20261022`（55439），各有独立 network/volume；无生产资源挂载。前端仅回环 4175 预览。Q131 旧库未复用。pnpm registry 身份验证受网络阻断后，用 npm 执行原有 scripts；Chromium 缺 NSS 的首次环境失败经 /tmp 局部运行库修复后通过。
- **命令与映射**：Ruff、compileall、唯一 head 044、全量 pytest、PostgreSQL unittest、type-check/Vitest/build、Chromium smoke 与 diff 检查；详情及 AC-AI-02/24/30/31/32、AC-R11-09 映射见报告 §3/§5。下一步为生产兼容底座/正式选择题写入→CI 隔离与真库车道→独立预发布候选包证据→主线/切流决策。
- **文件**：新增本报告，同步 DEVELOPMENT、本台账、AiMcpIntegration、FutureImprovements、ExamPracticeSystem；未修改业务代码或现有测试。

### 3.79 主线准入 P1 整改：Q135 生产 pgvector 底座 + Q136 正式选择题契约（2026-10-22）

**来源**：[主线准入审查](AiFoundationMainlineReadinessReview20261022.md) 的 Q135/Q136；同步处理 CI 的 Q137/Q138。

- **Q135 生产底座接线**：`docker-compose.yml` 的 db 改为 `${POSTGRES_IMAGE:-epcs-postgres-pgvector:16-alpine-0.8.6}`
  （同底座 Alpine + pgvector 0.8.6，构建见 `docker/pgvector-pg16-alpine/build.sh`）。验证：生产库逻辑副本
  （`pg_dump`/restore；起点 `030`、1 用户、0 题）升级到 `044`、`vector 0.8.6`、用户数据保留；空库 +
  三 AI 开关全关升级同样 `044`。CI 在 repository job 加静态断言（compose 必须引用 `epcs-postgres-pgvector`）；
  镜像构建 + 空库全关迁移验证放在发布期（runner 下载 Alpine 包过慢）。
  **未部署**：生产运行库/容器未动。
- **Q136 正式选择题契约**：`ai_audit.formalize_after` / `formal_choice_payload` 复用
  `answers.validate_choice_options` / `validate_choice_answer`。提交侧暂存前规范化（字母→选项原文、
  多选→JSON 文本数组、dict→按键序文本数组），`validate` 回显规范化 `after`；不可表示报
  `AFTER_FORMAL_CONTRACT_VIOLATION`（保留规则层定位）且零写入。审批侧 `accept` / `accept_edited`
  再规范化；`_changed_evidence_fields` 按正式形态比较 options，形态差异不再要求 citation。
- **Q137/Q138 CI**：数据库容器名/端口按 job 唯一并只绑回环、只清理自身资源；新增 `ai-postgres` job
  （精确 `exam_system_ai_test`、先迁移后注入 `AI_TEST_DATABASE_URL`）。
- **用例**：新增 5 项 Q136 端到端回归（单选字母、dict 选项、多选字母、accept_edited、不可表示零写入）。
- **门禁（实测）**：默认 `pytest -q` **769 passed / 135 skipped / 210 subtests**；AI 真库
  **881 passed / 23 skipped / 255 subtests**；`unittest` 900 项 OK；`ruff` / `compileall` 通过；
  `alembic heads` 唯一 `044 (head)`。无新迁移。完整判定待审计方复核。

### 3.80 主线准入整改独立复核（2026-10-22）

独立复核 `9651fe1` / `e180438`，fetch 后本地与远端 feature 均为 `e180438`。后端 AI 真库全量 **881 passed / 23 skipped / 255 subtests**，Ruff、compileall、前端 type-check 通过。Q135 的 Compose 接线及 Alpine/musl 镜像全关迁移通过（独立空库、030 + 1 夹具用户均到 044，vector 0.8.6）；Q136 上轮 list/字母与 dict 两个反例均修复（正式答案北京、学生判分 true、题目实际 GET 200）。**仍不放行合入 main 作为上线测试候选**：新 Q139（P1）规范化不幂等，选项正文为乱序字母时，无引用候选暂存/编辑答案 A，普通、编辑后、批量接受均写 C 并导致判错；新 Q140（P1）两平台出包仍固定导出原版 PostgreSQL，与新 Compose 依赖不一致，仅重出包仍会缺数据库镜像。Q137/Q138 常规工作流配置已整改；CI #48 全绿为所有者报告，本轮未独立读取远端完整日志。先修 Q139/Q140，再按最终不可变包补真实副本升级/恢复、核心浏览器链、容量、监控/告警与签字。Q132 仍未落地；旧包 `4b49a99` 不代表当前候选；未触碰生产或 Q131 旧库，未合并、提交、推送或部署。

- **证据**：Q139 三条真库路径均 accepted、零 citation、正式 A→C；Q136 原反例两路 GET 200/判分 true；新 Alpine 专用项目回环 55440，两库全关迁移到 044，用户夹具保留。
- **边界**：新 Alpine 库是人工夹具，本轮没有再次取得生产逻辑副本；未执行真实出包，Q140 为两平台脚本/制品校验器/包级演练与 Compose 的确定性静态不一致。
- **交付**：本轮只更新文档；命令、结果、AC 映射、文件与后续顺序见 [整改复核报告](AiFoundationMainlineFixReview20261022.md)。

### 3.81 主线准入复核整改：Q139 答案规范化幂等 + Q140 离线包数据库镜像（2026-10-22）

**来源**：[整改复核报告](AiFoundationMainlineFixReview20261022.md) 的 Q139/Q140。

- **Q139（P1）答案规范化幂等**：`_formal_answer()` 原文优先、幂等（选项正文是 `A`/`B`/`C` 时不再当
  位置键）；新增 `_option_items()` 在 dict→list 时保留原键；`formal_choice_payload()` 只转换一次；
  `decide_proposal()` 在证据/引用/规则检查与写入前算出唯一最终载荷（批量失败折算单项）。新增 6 项用例，
  真库 11 项复核（普通/编辑后/批量 + 判分 + 零写入）全 PASS。
- **Q140（P1）离线包**：manifest 升 **Schema v2**，新增必填 `database_image`/`database_image_id`，固定
  制品改为 `postgres-pgvector-16-alpine.tar`（旧 stock tar 拒绝）；两平台出包按 `POSTGRES_IMAGE`
  （缺省 `epcs-postgres-pgvector:16-alpine-0.8.6`）inspect+save 并写 manifest；包级演练加载并核对
  三个镜像 ID。校验器正/负向冒烟通过（v1、缺 database_image、非法 ID、缺新 tar 均拒绝）。
- **门禁（实测）**：默认 `pytest -q` **782 passed / 135 skipped / 221 subtests**；AI 真库车道
  **894 passed / 23 skipped / 266 subtests**；`unittest` **913 项 OK**；`ruff` / `compileall` 通过；
  `alembic heads` 唯一 `044 (head)`；`bash -n` 三个脚本通过。无新迁移。
- **未覆盖**：PowerShell 脚本未在 Windows 实跑；真实离线包未重出、未在无预装镜像目标机做包级演练；
  校验器只绑定镜像引用/ID/tar 摘要，镜像内 vector 仍需目标机验收。完整判定待审计方复核。

### 3.82 上线测试准入独立检核（2026-10-23）

独立复核 `f220685`（fetch 后本地/远端 feature 一致）。后端 AI 真库全量 **894 passed / 23 skipped / 266 subtests**，发布链 **62 passed / 8 skipped / 54 subtests**，Ruff、compileall、前端 type-check、bash 语法和唯一 head 044 检查通过。Q139 单选三审批路径均保留 A 且判对；Q140 Schema v2/三镜像导出加载指定路径已落实。

新增 **Q141/Q142（P1）**：多选 JSON 答案仍按字母键解析，审批重复规范化，真库普通/批量接受写错选项，编辑后接受可零引用将正确 A/B 改为 B/C；数据库镜像只绑定包，出包不解析 `.env`、两平台 runner 不核数据库引用/ID，实际 Compose 可运行另一镜像。

**暂不放行合入主线作为上线测试候选或真实数据切流；可继续独立预发布整改和验收。** 先修 Q141/Q142，再冻结候选、重出真实离线包并补副本升级/恢复、核心浏览器链、容量、监控、灰度和签字。CI #49 为所有者报告，未独立读取完整日志；PowerShell/真实包终验仍未完成。未触碰生产与 Q131 旧库，未提交、推送、合并或部署。

- **独立证据**：单选普通/编辑后/批量接受均 A 不变、零引用、判分 true；多选三路径反例与 `.env` 出包/真实 Compose 渲染对照、runner 动态故障注入详见 [报告](AiFoundationPreReleaseReview20261023.md)。动态发布证据使用假 Docker，不冒充实际上线成功。
- **交付边界**：只更新文档；未跑真实出包或包级演练，未复做生产副本升级/恢复。命令/结果、完整文件、AC 映射与推进顺序在报告内。

### 3.83 上线测试准入复核整改：Q141 多选幂等 + Q142 数据库镜像贯穿发布（2026-10-23）

**来源**：[上线测试准入检核](AiFoundationPreReleaseReview20261023.md) 的 Q141/Q142。

- **Q141（P1）多选答案**：`_multiple_tokens()` 逐项原文优先解析，JSON 正文不再当字母键；连续规范化
  稳定（`["A","B"]` 不变），字母 `AC` / 分隔文本 / dict 非连续键按预期映射。审批先算唯一载荷、
  写入只做幂等复核；编辑后真改答案无引用仍拒绝。新增 7 项用例，真库 9 项复核全 PASS。
- **Q142（P1）数据库镜像贯穿**：两平台出包直接读取最终 Compose 渲染的 `services.db.image`
  （空白/`export`/引号/插值/空进程覆盖均交给 Compose）；`release.sh`/`.ps1` 在停机备份前核对该渲染值、
  已加载 image ID 与运行中 db 容器真实 ID，不符即拒绝并给出显式重建指令。新增 6 条动态用例与
  `docker compose config` 静态断言。
- **门禁（实测）**：默认 `pytest -q` **797 passed / 135 skipped / 221 subtests**；AI 真库车道
  **909 passed / 23 skipped / 266 subtests**；`test_release_runner.py`
  **66 passed / 8 skipped / 54 subtests**；真库多选复核 9/9；`ruff` / `compileall` 通过；
  `alembic heads` 唯一 `044 (head)`；`bash -n` 通过。无新迁移。
- **未覆盖**：PowerShell 未在 Windows 实跑；真实离线包与目标机 vector/迁移/数据保留终验仍未完成；
  发布包尚未按当前候选重出。完整判定待审计方复核。

### 3.84 1948006 整改独立复核（2026-10-23）

独立复核 `1948006`，fetch 后本地/远端 feature 一致。AI 真库全量 **905 passed / 23 skipped / 266 subtests**，发布测试 **66 passed / 8 skipped / 54 subtests**，Ruff、compileall、type-check、bash 语法、唯一 head 044 通过。Q141 多选幂等和 9 个独立审批服务链场景通过（单选 3、多选 6），真实改答案无引用拒绝且零写入，按指定范围关闭。Q142 原四拒绝分支及普通 `.env` 出包路径通过。

**Q142 仍有 P1 配置解析缺口，暂不整体关闭**：POSIX 脚本只匹配 `^POSTGRES_IMAGE=`，合法 `.env` 的等号空白、前导空白、export 前缀会被忽略；真实仓库 Compose 取 custom 镜像，exporter/runner 却按缺省导出并对账通过。空进程变量也会与 Compose 覆盖语义不同。真实 Compose 渲染 + 隔离命令序列已复现；不是实际生产上线故障。

**可继续独立预发布测试，仍不放行合入主线作为真实数据上线测试候选。** 先从最终 Compose 渲染取 db.image 并保留身份拒绝保护，再冻结/重出 v2 真包，补目标机终验、真实副本升级恢复、核心浏览器、容量、Q132 监控、灰度与签字。PowerShell 与真实包未实跑；CI #50 全绿来自所有者，未独立读取全日志；未触碰生产或 Q131 旧库，未提交、推送、合并或部署。 完整命令/结果、AC 映射、文件、边界和推进顺序见 [本轮报告](AiFoundationFixVerification1948006_20261023.md)。

#### Q141 关闭归档（历史现象与施工记录）

以下从 FutureImprovements.md 移入，历史反例和施工记录保留；最新状态为本节的指定服务链复核通过。

**现象**：正式多选 options=["B","C","D","A"]，JSON 答案 ["A","B"] 连续规范化变为 ["B","C"]→["C","D"]→["D","A"]。真库带原文普通/批量接受的暂存值为 B/C、最终 D/A，学生 A/B 判错；无引用 tags 候选编辑答案 D/A，首先被转为与原值相同的 A/B，门控放行，写入阶段再次转换为 B/C，正式与候选引用均 0。

**诊断**：Q139 的原文优先只覆盖 single；multiple 仍用字母优先解析器解释 JSON 正文。decide_proposal 提前转换后，_apply_to_question 仍再次转换，最终载荷并未保持一致。单选指定修复已独立通过，不能外推到多选。

**建议方案**：正式 JSON 数组按选项正文解释并保证幂等；字母输入在明确边界转换。证据差异、引用、规则与最终写入使用同一结果，禁止写入前再解释答案；补多选乱序字母、原键映射、三审批路径及真实判分/拒绝零写入。见 [本轮报告](AiFoundationPreReleaseReview20261023.md) §2、台账 §3.82。

**整改（2026-10-23）**：
- 新增 `_multiple_tokens()`：多选答案按 JSON 数组/逗号顿号/整串正文拆条，逐项**原文优先**
  （`casefold` 匹配），只有整条既不是正文、也不是分隔文本时才把纯字母串展开成键序列；
  去重后按正式 JSON 输出。连续规范化不再漂移（`["A","B"]` 保持不变）。
- 审批写入仍复用同一份规范化载荷（`decide_proposal` 先算、`_apply_to_question` 幂等复核），
  预览/暂存/写入一致；编辑后真正改答案且无引用仍被 `CITATION_REQUIRED_FOR_EVIDENCE` 拒绝。
- 用例新增 7 项：多选乱序字母正文幂等、普通/批量/编辑后 no-op 接受、编辑后真改答案拒绝、
  字母输入 `AC` 兼容、dict 非连续键；真库 9 项复核（普通/批量/编辑后 + 判分 + 拒绝零写入）全 PASS。
- 门禁：默认 `pytest -q` **793 passed / 135 skipped / 221 subtests**；真库复核 9/9。


### 3.85 2de2705 整改独立复核（2026-10-23）

独立复核 `2de2705`，本地与远端 feature 一致。AI 真库全量 **909 passed / 23 skipped / 266 subtests**，发布链 **70 passed / 8 skipped / 54 subtests**；Ruff、compileall、type-check、bash 语法与唯一 head 044 通过。八类真实 Compose 配置分别执行 exporter/runner，共 16 个正向场景通过；实际渲染与 manifest 不同会在停机前拒绝。**Q142 配置解析与数据库身份绑定 P1 按本轮范围关闭。**

新增 **Q143 / P2**：`release.sh` 的渲染管道末尾 `|| true` 会吞掉非零退出码；故障注入“真实配置 JSON + 强制退出 17”时，exporter 正确拒绝，runner 却继续停机/数据库/开放前端命令序列并返回 0。未观测到真实 Compose 自然产生该组合，未实际切流；不提升为新 P1。建议先独立检查渲染退出码，再解析 JSON，并补拒绝用例。

可继续独立预发布、准备候选；**真实数据上线测试与生产切流仍未放行，也未批准主线合并**。先补 Q143，再冻结/重出 v2 真包并完成无预装目标环境的 vector/迁移/用户保留与恢复，以及当前候选浏览器、容量、Q132 监控、灰度和签字。PowerShell 与真包未实跑；CI #51 全绿来自所有者。本轮未触碰生产或 Q131 旧库，未提交、推送、合并、部署。 命令/结果、文件、AC 映射、边界见 [报告](AiFoundationFixVerification2de2705_20261023.md)。

#### Q142 关闭归档（历史现象与施工记录）

以下为原 FutureImprovements.md 记录，保留历史状态；本节最新结论为配置/身份指定范围通过，渲染失败状态另记 Q143。

**现象**：仅在临时 .env 设置 POSTGRES_IMAGE=registry.local:5000/epcs-postgres-pgvector:custom，真实出包脚本（Docker/Git 隔离）rc 0、manifest 仍选缺省镜像；真实 Compose 渲染却使用 custom。runner 动态注入缺数据库镜像、错误 ID、.env 指向 stock 三路均未查询数据库身份，继续数据库阶段/开放前端命令，rc 0。

**诊断**：两平台 exporter 只读取进程环境、不解析 .env，配置源与 Compose 不一致。v2 校验器和包级演练虽返回/核验数据库身份，两平台 release 仍只对应用双镜像约束，数据库字段未用于停机前拒绝。runner 证据为假 Docker 命令序列，不声称实际数据库/服务在错误镜像上成功。

**建议方案**：从最终 Compose 解析 db.image，或统一配置并在不一致时拒绝；停机/备份前将 manifest 数据库引用/ID 与实际配置、已加载及运行容器的真实 image ID 对账，显式满足镜像升级前置后再迁移。补两平台 .env/进程变量和错误身份拒绝回归；真实包仍须验证 vector 与数据保留。见 [本轮报告](AiFoundationPreReleaseReview20261023.md) §2。

**整改（2026-10-23）**：
- **配置源统一（A）**：`export-images.sh` / `.ps1` 不再自行解析 `.env`，直接读取
  **最终 Compose 渲染**的 `services.db.image`（`docker compose config --format json`）。Compose
  负责空白/`export` 前缀/引号/插值/空进程覆盖/override 文件；渲染失败即拒绝出包。真实 Compose
  对照：`POSTGRES_IMAGE=custom`、`POSTGRES_IMAGE = custom`、前导空白、`export POSTGRES_IMAGE=custom`
  均为 custom；`.env` custom 且进程变量为空时回落缺省。
- **发布入口核验（B）**：`release.sh` / `.ps1` 读取 manifest 的 `database_image` /
  `database_image_id`，在停机/备份之前依次核对：目标机最终 Compose 渲染的 `services.db.image`、
  镜像已加载、已加载 image ID、已运行 db 容器的真实 image ID；任一不符即拒绝，并给出
  `docker compose up -d --force-recreate db`（保留 pgdata 卷）的显式升级指令。
- 测试：新增 6 条动态用例——缺数据库镜像、ID 不符、Compose 漂移、运行容器仍是旧镜像（均断言在
  `stop backend frontend` 之前失败），以及 `.env` 带等号空白时按 Compose 渲染取值、空进程覆盖时
  跟随渲染回落缺省；静态 pin 改为断言两平台必须调用 `docker compose config`。
  `pytest -q tests/test_release_runner.py` **70 passed / 8 skipped / 54 subtests**。
- 未覆盖：PowerShell 未在 Windows 实跑（本机无 pwsh），只做静态 pin 与人工审阅；真实离线包
  与目标机 vector/迁移/数据保留终验仍需在发布前完成。

**独立复核（2026-10-23，1948006）**：Q142 原四条拒绝均在停机前失败、普通 `POSTGRES_IMAGE=...` 出包与实际 Compose 一致；但手写解析仍未覆盖 Compose 合法语法与空进程覆盖，**P1 不整体关闭**。

**剩余现象**：`.env` 为 `POSTGRES_IMAGE = registry.local/pgvector:custom`、前导空白或 `export POSTGRES_IMAGE=...` 时，真实仓库 Compose 使用 custom，POSIX exporter 却导出缺省（rc 0），runner 对缺省 manifest/运行容器核验后继续停机/数据库阶段/开放前端命令（rc 0）。空进程 `POSTGRES_IMAGE=""` + 普通 custom `.env` 时，出包 custom、Compose 反而用缺省。

**剩余诊断**：`sed s/^POSTGRES_IMAGE=//` 过滤与 shell `:-` 的取值语义不能代替 Compose dotenv/插值；身份检查检查到了错误配置源。runner 为假 Docker 动态序列，非实际切流；PowerShell 仅静态审阅，不能外推全部 POSIX 结果。

**后续建议**：出包和发布共用最终实际 `docker compose config --format json` 的 db.image，渲染失败即拒绝；再对账 manifest/加载 ID/运行 ID。补空白、export、引号/注释、插值、空进程与 override 对照。完整结果见 [本轮复核](AiFoundationFixVerification1948006_20261023.md) §3，进度 §3.84。


### 3.86 2de2705 复核整改：Q143 渲染失败码（2026-10-23）

**来源**：[2de2705 整改独立复核](AiFoundationFixVerification2de2705_20261023.md) §3。

- `release.sh` 先独立捕获 `docker compose config` 输出并检查退出码（失败即拒绝），成功后再单独解析
  `services.db.image`；不再用 `|| true` 把「有可解析输出的非零退出」当成成功。
- 新增 2 条「完整 JSON + 渲染 rc 17」用例（runner/exporter），断言未停机/备份、未进入数据库阶段、
  未执行 `docker save`。
- **门禁（实测）**：发布链 **72 passed / 8 skipped / 54 subtests**；默认 `pytest -q` **799 passed /
  135 skipped / 221 subtests**；AI 真库 **911 passed / 23 skipped / 266 subtests**；`ruff` /
  `compileall` 通过；`alembic heads` 唯一 `044 (head)`。无新迁移。

### 3.87 下一版打包路线决策：两镜像包（2026-10-23）

**决策**：当前候选（`4bdb4db`）维持 **Schema v2 三镜像 + source** 的离线包，先完成冻结、真包与目标机终验后上线；
**下一版**改为两个镜像包：① 项目单镜像（后端 + 前端 `dist` + 源码 + 发布脚本，FastAPI 托管 SPA）；
② pgvector PostgreSQL 镜像。详见 [FutureImprovements Q144](FutureImprovements.md)。

- **关键约束**：PostgreSQL 包不能换成 stock 官方镜像——迁移 `032` 无条件 `CREATE EXTENSION vector`，
  AI 全关也会执行，stock 镜像会失败（Q135 实测）；必须用同底座的 pgvector 等效镜像。
- **不改的东西**：离线包从不含数据库数据，这一点当前已满足；数据库数据仍由目标机 pgdata 卷与备份恢复负责。
- **下一版范围**：新多阶段 Dockerfile、FastAPI 静态托管与 SPA fallback、compose 收敛为 app/worker/db、
  manifest Schema v3（两制品两身份）、出包/演练/发布入口与测试文档同步重做。

### 3.88 线上原地副本演练脚本（数据不出机，2026-10-23）

**背景**：线上数据库敏感、不允许导出。R11-S3-1「线上 014 副本升级/恢复演练」改为**在线上机器原地执行**。

- 新增 `scripts/onsite_014_copy_drill.sh`：只读 `pg_dump` 到本机临时目录（权限 600）→ 灌进独立临时容器
  （独立网络/卷、不挂生产卷、不发布端口）→ 用发布镜像跑 `release_check --phase database`
  （起点预检、024 重复 session 预检、`alembic upgrade head`、回填 dry-run、只读对账、终点复核）
  → 核对行数与 `vector` 版本 → 同一副本恢复到起点验证回滚可行性 → 自动清理容器/网络/副本。
- **数据边界**：生产容器不停、生产库不写、副本不出机；报告只含版本号、行数、镜像 ID 与步骤状态。
- **自测证据**：在本机预发布实例（起点 `030`）实跑通过——副本 `030 → 044`、`vector 0.8.6`、
  7 张表行数与基线一致、同一副本可恢复到 `030`；临时容器/网络已清理，报告无业务内容。
- 线路图 §3.5 与 `docs/DEVELOPMENT.md` 已同步；线上按默认 `014` 起点执行。

### 3.89 Q145：发布入口支持 `--expect-revision`（2026-11-26）

- `release.sh` / `release.ps1` 新增 `--expect-revision` / `-ExpectRevision`（默认 `014`），
  透传给 `release_check --phase database`；实际版本不一致仍由 precheck 拒绝，未放宽校验。
- `release.sh` 增加起点字符白名单校验，可疑输入启动前 `exit 2`。
- 用例新增 4 项（静态 pin + 动态透传 + 可疑输入拒绝）；`test_release_runner.py`
  **76 passed / 8 skipped / 56 subtests**；默认 `pytest -q` **803 passed / 135 skipped / 223 subtests**；
  `ruff` / `compileall` 通过。非 014 起点实例（如本机 `030`）可走同一发布车道。

## 4. AC 映射

| AC | 要求 | 当前状态 |
|---|---|---|
| AC-AI-01 | 隔离 PostgreSQL 16 可启用 pgvector 并完成 upgrade；现有题目和成绩数据不变化 | **前半句 ✅**（§3.5：空库 upgrade 到 `030`；§3.11 起为 `031`，§3.12 起为 `032`，且扩展自 `032` 起**由迁移建出**）。**后半句未验**：「现有数据不变化」需要真实数据副本 ⇒ 待 S3-1 的线上 014 副本 |
| AC-AI-02 | 应用关闭 AI 功能开关后可在保留新增表和 extension 的情况下运行 | **最新复核（§3.85）：Q142 配置/身份指定范围通过；Q143 渲染失败状态待修；兼容迁移历史证据保留，真实业务副本/恢复待最终包验证。** **✅**（§3.12）：三个开关全 `false` 起应用、由其 lifespan 跑到 head，主流程全部可用，五张新表与 `vector` 扩展保留；并且关掉 `AI_SOURCE_ENABLED` 时资料库整块接口 503 + `FEATURE_DISABLED` —— §14.2 的「应用回滚靠关开关完成」由此**真的成立** |
| AC-AI-03 | 测试环境无法连接生产数据库或生产原文目录 | **✅（Q72 整改后恢复无保留判定）**：生产库未发布到宿主、测试库在独立 compose 网络与独立卷内、守卫在连接前就拒绝非回环/非测试库名目标；生产原文目录由 `check_storage_root` 拒绝（含父目录与 `/data/` 容器路径）。**Q72 补口**：新演练入口 `ai_fullchain_drill.py` 现在在创建 engine/启动 worker 之前强制 `check_database_target` + `check_storage_root`（负向用例取证，§3.26）。**残余**：本仓库无 CI 强制所有测试入口调用守卫 |
| AC-AI-04 | 管理员上传合法 PDF/DOCX 后获得 document/version 和 job ID | **✅**：`test_source_documents_api.py::UploadEndpointTests` + 真库冒烟 §3.11 |
| AC-AI-05 | 上传期结构错误（超限、伪造 MIME、损坏文件、ZIP 炸弹）返回结构化 413/422 且不落任何行；**无文本资料由 worker 在处理期判定**（Q64 修订后的口径，见 `AiMcpIntegration.md` §16.2） | **✅（按修订口径）**：上传期四类负路径逐条断言状态码 + `{code,message,context}` 且不落任何行（`_assert_nothing_persisted`）；无文本资料由 `test_source_documents_api.py::ProcessEndpointTests::test_material_without_text_is_decided_by_the_worker` 与 `test_ai_worker.py::test_failed_extract_does_not_queue_index` 验证 —— 上传/入队成功，worker 落成版本与任务同带的 `SOURCE_TEXT_NOT_FOUND` 结构化失败。旧台账把五类并成"同步 413/422"是实现 Q53 之前的表述 |
| AC-AI-06 | PDF 页码、DOCX 段落/表格 locator 可从 chunk 追溯到原件 | **✅**：PDF 每页一块且**不跨页合并**；DOCX locator 含表格号与行列；`ChunkEndpointTests` 与 `test_source_extract.py` 双向覆盖。**Q122 正文刷新指定路径通过（§3.68）；Q123 引用时效整改（§3.69）**：§6.3 刷新契约修订——`content_hash` 为落库正文逐字 SHA-256，`store_chunks()` 按正文逐字比较（宽度差异必写入、同文零写且不回填旧哈希、chunk ID 稳定、向量随正文刷新、引用时效逐字比对 + 算法身份）；检索所需宽度/空白规范化须独立实现 |
| AC-AI-07 | 同哈希文件不重复保存；新版本不覆盖旧版本及历史引用 | **✅**：同哈希返回既有版本（`reused=True`）且只 1 行版本；新版本前进 `current_version_id` 而旧版本行与其 chunk 保持不变。⚠️ 实现口径见 `source_documents.py` 模块文档：`storage_key` 唯一 + 「同哈希不重复保存」联立 ⇒ 一份内容只对应一个版本行。**Q54 收紧边界**：复用只在**同一资料内**成立，跨资料一律 `SOURCE_CONTENT_ALREADY_EXISTS`（在创建资料**之前**拒绝，不留孤儿资料）；真库车道上同资料同内容仍幂等复用（§3.16）。**Q67 补 HTTP 契约**：并发新建的输家现在拿到结构化 422（含归属上下文）而不是 500，数据库零孤儿 + HTTP 错误契约双闭环 |
| AC-AI-08 | 两个 worker 并发时同一 job 只执行一次，单任务失败不终止其他任务 | **✅（完整判定，§3.24/§3.26；Q73 整改后恢复）**：真库用例 `test_ai_jobs_live.py` —— 两线程 Barrier 竞争只领取一次、`SKIP LOCKED` 直接验证、事务 aborted 后仍能收尾。**Q59 补租约**：每次领取发不可复用 `claim_token`，心跳/进度/收尾全带 token 条件更新；**Q65 补业务写入租约**（三轮审计）：`assert_leased()` 在每个业务事务边界核验，已失租后才进入任务体的旧 worker 写不进 chunk/版本状态（`ExtractLeaseLiveTests` 真库双连接）；**Q70 补持锁核验**（四轮审计）：业务写入事务以 `FOR UPDATE` 持锁核验，锁持有到提交，核验后接管时序消除（真库双屏障用例）；**Q60/Q66 补在途互斥**：同型/同族在途复用 + 跨型冲突 409 + 执行层忙碌守卫三层（部分唯一索引 `uq_ai_jobs_active_extract` / `uq_ai_jobs_active_index` 兜底），双连接并发入队实测恰好一新一复用；**Q71 补交接窗口 409**（四轮审计）：`_resolve_existing()` 先查冲突后判复用，真库用例核对 `conflicting.id`。**双 worker 全链路故障注入演练（§3.24，2026-09-24）**：真实 worker 进程 + 桩 embedding 服务；复评 Q73 要求的两类冻结分支已改为确定性演练并重跑（§3.26）——非持锁（embed 窗口）拨过期直通 + 接管、持锁（`FOR UPDATE` 窗口）拨过期实测阻塞 2.0s 后释放恢复，14 项判定全 PASS；接管恰好一次、失败隔离、心跳监护、双 worker 并发分担全部取证 |
| AC-AI-09 | llama.cpp 维度探针通过后才允许写索引，维度不符明确失败 | **实现与测试就绪，不可判通过**：探针、先探后写、`EMBEDDING_DIMENSION_MISMATCH` 均有自动化测试（§3.13），但真实服务的 base URL 与**实测**维度仍缺（§9.3），探针从未对过真服务 |
| AC-AI-10 | 模型超时、断开、非法数值和数量不符均可重试且不产生半成品 ready 状态 | **自动化测试全绿**：`test_ai_embedding.py` 逐项断言重试语义（超时/半开连接/非有限值/数量不符可重试，4xx 不重试）；`test_ai_indexing.py` 断言中断后版本停在非 ready 且已完成批次保留；真服务重放待外部输入 |
| AC-AI-11 | keyword、semantic、hybrid 均只能返回题库绑定版本 | **测试绿（含真库车道）**：`test_ai_search_live.py` 实测 90201 绝不进 BANK_A、快照交集同样作用于向量腿；MCP 侧的调用口径属 P3/P4 |
| AC-AI-12 | Embedding 不可用时 keyword 可用并返回 `degraded=true` | **测试绿**：hybrid 降级带原因码；semantic 明确抛错、不静默变 keyword（不对称性已文档化并断言）；生产开关仍 `false` |
| AC-AI-13 | 更换 profile 可重建并原子切换，旧索引在验收前保留 | **测试绿（含真库）**：`activate_profile` 先清后设 + 部分唯一索引兜底；切换后旧 profile 的向量行实测仍在（SQLite 与真库双车道断言）。**Q57 增加启用闸门**：目标 profile 必须对每个可检索版本的**全部**当前 chunk 都有向量且 `text_hash` 与当前模板一致，否则 `EMBEDDING_PROFILE_INCOMPLETE` 拒绝启用 —— §5.5 的「重建 → 验收 → 切换」顺序由此被机制强制（§3.16） |
| AC-AI-14 | 10,000 资料 / ≥100,000 chunks 上数据库检索 P95 < 500ms 并记录端到端延迟 | **合成隔离库阈值通过，完整判定暂缓（§3.40）**：独立 10,000 资料/100,000 chunks、semantic P95 14.028ms；stub 模型延迟仅下界，真实模型端到端口径待测。 |
| AC-AI-29 | 管理员可接受、编辑后接受、驳回，并看到字段 diff 和原文定位 | **指定路径通过、完整判定暂缓（§3.49 → §3.50）**：Q108 题库筛选独立于 run 视图（跨运行查询不带旧批次、批量按钮禁用、两视图互斥），候选/正式引用表补"原文预览"列（组件测试 3 项）；Q110 伪造摘录在提交与审批两处被结构化拒绝；Q112 递增序号守卫——旧请求晚返回不再覆盖当前视图列表（含清空视图失效），组件测试 5 项；Q114 批次/运行列表乱序守卫——旧运行批次响应不再覆盖当前批次（含清空运行失效与运行列表刷新交错），组件测试 8 项（§3.50）；浏览器点击验收仍待进行。 |
| AC-AI-30 | 题目在 Agent 读取后被修改，审批返回 409 且不覆盖当前内容 | **指定路径通过（§3.44）**：Q104 锁后 `populate_existing` 强制刷新 + status 提交前捕获；同 item 四形态真库用例通过。 |
| AC-AI-31 | 批量接受逐项事务处理，失败项不回滚其他成功项 | **指定路径通过（§3.44）**：Q106 重复 item ID 入口拒绝（`DUPLICATE_ITEM_IDS`），报告与库内状态一致，缓存失效由真实成功数触发。 |
| AC-AI-32 | 接受后正式题目和结构化 citation 同事务一致，缓存及时失效 | **Q123 指定回归、Q136/Q139 原反例与 Q141 多选三审批服务链通过；Q141 已关闭（§3.84）。完整上线验收待实际业务/浏览器与发布证据，不外推本轮服务链。**：Q107 旧候选（NULL 哈希）写入被 `CITATION_HASH_MISSING` 拒绝、零部分写入，驳回后重提交全链真库取证；Q109 二次接受**替换**正式摘录并回报 `citations_updated`；Q110 摘录真实性双防线（提交 + 审批同源判定）；Q105 锁等待证据升级为 `pg_blocking_pids` 实测四变体。Q111 定案**当前依据集合**：接受在同一事务替换整题引用集合（未使用旧行删除、回报 `citations_removed`），换用不同 chunk 的真库回归通过；Q113 引用继承规则已落地：无引用非事实候选保留原正式引用集合（零写入）、带引用候选仍整组替换，SQLite 四形态 + 真库回归通过（§3.50）。新候选哈希检查不变（§3.44）。**Q115 整改（§3.52）**：提交与审批两层同源证据规则——无引用候选改动 `answer`/`explanation`/`options`（按实际值不等判定，值相等视为未变）即 `CITATION_REQUIRED_FOR_EVIDENCE`，`accept_edited` 按最终载荷重判；拒绝时题目与正式引用零部分写入，批量路径 SAVEPOINT 逐项隔离。SQLite 4 项 + 真库「先建 A 来源 93151 → 无引用改 B 被拒 → 带 93152 引用改 B 接受」全链回归通过。**Q116 整改（§3.54）**：`content` 按潜在事实字段纳入同一判定——无引用候选仅允许**纯排版变换**（NFKC 折叠 + 去空白/标点后信息字符与数字串切分一致），题干改写与证据字段同等要求 citation；提交/普通接受/编辑后接受/批量/旧候选同源复拦、零部分写入，SQLite 全套 + 真库三形态回归通过。**Q117 整改（§3.56）**：纯排版判据改为**安全变换白名单**——宽度折叠仅全角 ASCII 变体（U+FF01–U+FF5E）+ 空白/句读装饰的上下文忽略（数字间空白与数字间 `。` 按数值分隔符保留；`！？!?` 紧邻 ASCII 字母/数字时按阶乘/运算符语义保留），负号、小数点、数学式、单位连字与上标/下标保留语义；删负号、折上标等题干改写两层同源要求 citation。SQLite 纯函数 13 例 + 审计复现路径（拒绝零部分写入、排版变换放行）、真库 `-5°C` 三形态（提交侧拒、旧候选 accept 拒、白名单变换接受且 `removed=0`）回归通过。**Q118 整改（§3.59）**：句读保留条件补**表达式符号语境**——`(5)!`/`(5)!=120` 的 `!` 与任意数字（`٥`）、非 CJK 字母（`α`）邻接的 `！？!?` 均按符号保留（`?` 不套用表达式符号规则，括注后 `？` 仍断句）；SQLite 白名单表 6 反例/3 正例 + 阶乘复现路径（拒绝零部分写入）、真库 `(5)!` 三形态（提交/普通接受双拒零写入、白名单变换接受且 93154 保留）回归通过；Q117 真库夹具初始来源与题干对齐（chunk 93153）。**Q119 整改（§3.61）**：句读保留翻转为**默认保留**，断句装饰例外收窄为左邻 CJK 汉字或「全角 `？` + 左邻全角 `）`」两条；`!`/`！` 表达式符号邻接集合补入开括号；判定基于原字符（不先折叠）。正则 `(a)?`→`(a)`、逻辑 `!(x)`→`(x)` 题干改写两层同源 `CITATION_REQUIRED_FOR_EVIDENCE`、零部分写入；SQLite 3 反例/3 正例与专用用例、真库六形态（提交/旧候选接受/编辑后接受/批量拒绝 + 白名单放行且 93155 保留）回归通过。**Q120 整改（§3.63）**：ASCII `?`/`!` 在汉字后翻转为**默认保留**（`_expression_context()` CJK 分支改为 `return char in "?!"`），可忽略句读只剩两条——左邻 CJK 汉字的**全角** `！？`（`什么？`/`对的！`）、全角 `？` 且左邻全角 `）`（`（已修正）？`）；按审计裁决弃 `？`→`?` 换算正例、保全角句读正例。正则 `汉?`→`汉` 题干改写两层同源 `CITATION_REQUIRED_FOR_EVIDENCE`、零部分写入；SQLite 3 反例翻转与正例收窄 + `test_cjk_char_regex_quantifier_stem_rewrite_rejected`（validate/submit 拒且 `staged_count=0`、旧候选 accept 与 accept_edited 双拒且题干/答案/引用零写入）、真库五形态（提交/旧候选接受/编辑后接受/批量拒绝 + 删全角 `？` 放行且 93156 保留）回归通过。**Q121 整改（§3.65）**：排版豁免机制整体移除——`content` 任何改写即证据变更，无引用候选只能动 `tags`；引号内句读/空白/宽度四字面量在 validate/submit、旧候选普通接受、编辑后接受、批量四条路径全拒绝且零部分写入，真库句号路径五形态（含携带 93157 引用的正例对照）回归通过；审计要求的纯函数反例随判定通道移除，适配为端到端用例（供审计复核）。**Q122 整改（§3.67）**：引用时效与正文刷新统一逐字哈希——提交后原文仅宽度刷新即 `CITATION_STALE`（候选冻结在提交时快照）；§3 正例补强为引用匹配新字面量的 93158 并验证审批后题干/答案/正式摘录一致更新。**Q123 整改（§3.69）**：引用快照补算法身份 `LITERAL_HASH_ALGO`（迁移 043 的 `chunk_content_hash_algo`）——提交现场取实际正文逐字哈希（不复制 chunk 行历史值），审批三段判定（NULL → `CITATION_HASH_MISSING`、算法身份不符 → `CITATION_HASH_LEGACY`、锁内重算不符 → `CITATION_STALE`）；旧口径裸摘要与新逐字摘要同值不再误接受，三路径拒绝零部分写入、旧快照不回填。 |
| AC-AI-33 | 未来练习读取新题目内容，既有考试会话和历史成绩快照保持不变 | **代码路径通过，完整场景待验（§3.40）**：接受只改当前题目，既有 Attempt 快照用例通过；实际考试会话与未来练习端到端未独立跑。 |
| AC-AI-36 | Agent 中断后可从 audit status 和 cursor 继续，不重复提交候选 | **预设 HTTP 客户端恢复 6/6 通过，真实 Agent 判定暂缓（§3.40）**：两处真实丢响应与幂等续跑复现；尚无 Codex/OpenCode 本体中断续跑证据。 |
| AC-AI-15 | 无令牌、错误 scope、过期或撤销令牌访问 MCP 均被拒绝 | **测试绿（SQLite + 真库双车道；Q62 收口后）**：四种 reason（`MALFORMED`/`UNKNOWN`/`REVOKED`/`EXPIRED`）+ `SCOPE_NOT_ALLOWED`；闸门 503；审计记 `denied`。**Q62 收口**：鉴权提前到**一切协议分类之前** —— 无令牌的 `notifications/initialized`、非法 JSON、非法 JSON-RPC 现在都是 401 + 匿名 `denied` 审计，不再存在拿到 202/400 的旁路。**Q68 收紧匿名审计内容**：未认证路径的审计 `tool` 只可能是白名单协议方法名或 `(unparsed)`，匿名调用者不再有往审计表写自选内容的通道 |
| AC-AI-16 | 题库重名时 `resolve_bank` 返回 ambiguous，不自动选择 | **测试绿**：重名返回 `ambiguous` + 候选列表，语义由 status 单一字段承载，连"精确匹配唯一就自动选"都不做 |
| AC-AI-17 | MCP 工具列表不存在正式题目写入、删除和审批工具 | **P4 暂存工具已加入，正式写题边界仍成立**：tools/list 现有 10 个工具，包含 `submit_audit_proposals`，只写审核暂存；未知工具在分发层拒绝，仍无正式题目写入、删除、审批工具。Q75～Q79 整改已落地（§3.31），完整判定待审计复核。 |
| AC-AI-18 | MCP 不能跨题库读取未绑定资料或通过任意路径读取服务器文件 | **既有越界保护有效；Q76 已收口（§3.31）**：read 对越界 chunk 统一 `out_of_scope`，无任意路径入口；search 在候选与排名前套 run 快照（`snapshot_strict`），停用资料对 search/read 语义一致（已启动运行按快照可用、新运行两者 unavailable），一致性有双工具用例。 |
| AC-AI-19 | 调用审计不包含令牌、完整原文或题目答案 | **测试绿（Q56 + Q63 收口后）**：`record_audit` 的参数形状就是白名单（想记正文也塞不进）；query 全文不出现在审计行；鉴权失败只写固定匿名标记 `(anonymous)`。**Q63 补齐盲区**：畸形 `params`、非法 JSON、非法 JSON-RPC、工具层未预期异常（→ `INTERNAL_ERROR`）现在全部留审计（`denied`/`error`），不存在"调用过但审计里没有"的路径。**Q69 补真库证据**：工具把 PG 事务打进 aborted 后，兜底先回滚再审计 —— 结构化结果与审计行同時交付（`McpAuditResilienceLiveTests`） |
| AC-AI-20 | 原文中的提示注入文本不会扩大工具 scope 或绕过 proposal 审核 | **机制面部分就绪，完整判定待 P4/P5 复验**：工具 scope 与 run 属主检查已实现，暂存提交没有正式题库写入口；真实提示注入及审核绕过尚未完成演练。 |
| AC-AI-21～24 | 有/无原文能力、候选种类与两层拒绝 | **指定用例已落地，完整判定待审计复核**：五态能力、无原文格式/结构/疑似问题可暂存，解析/事实/答案类在 validate/submit 同源拒绝；Q75～Q79 整改已落地（§3.31）。 |
| AC-AI-25 | 非 ready 五态区分且准确统计跳过解析 | **Q75/Q77 整改已落地（§3.31）**：统计不再按 `json` 列分组，跳过解析数/已读数基于真实 COUNT；隔离 PG 上 0/1/多种标记的 status/finish 计数实跑核对。完整判定待审计复核。 |
| AC-AI-26 | 新绑定资料不扩大旧 run 范围 | **Q76 整改已落地（§3.31）**：快照在候选与排名前生效且不回查实时绑定；top_k 挤占与停用一致性用例双覆盖。完整判定待审计复核。 |
| AC-AI-27 | 证据不足/资料冲突标记且不能批量接受 | **Q79 整改已落地（§3.31）**：risk_flags 门控有用例；after 白名单 + 应用后复检、服务端构造 before 快照均已实现并有双层用例。P5 批量审批未实现。 |
| AC-AI-28 | 重复幂等键不生成重复 proposal | **Q78 整改已落地（§3.31）**：flush 冲突纳入事务处理（条目 SAVEPOINT 化）、逐项结果持久化后原样重放；真库双连接屏障并发（同批次键 / 同条目键）与混合批次重放均取证。 |

---

## 5. 决策与建议

1. **【2026-09-23 已决策】采用「自建 Alpine 等效镜像」，不换官方 Debian 版。**
   做法：`postgres:16-alpine`（摘要固定）内编译 pgvector 0.8.6，产物拷进**同一个**干净底座。
   依据 §3.10 的 A/B 实测 —— 候选镜像与生产底座在排序 / 范围查询 / 唯一约束 /
   索引 vs 顺序扫描上**逐项一致**，`version()` 报的仍是 `x86_64-pc-linux-musl`，
   镜像体积也与底座完全相同（420MB；官方 Debian 版是 621MB）。
   制品：`epcs-postgres-pgvector:16-alpine-0.8.6`，ID `sha256:4853d463…`（跨构建恒定）。
   ⚠️ **尚未接线到 compose**：把生产的 db 服务切到这个镜像属于**发布变更**，
   必须与 AI 迁移一起、在 R11-S3 之后走流程，并在 S3-1 的真实副本上复跑一次 A/B。
2. 若将来仍不得不换到 glibc 底座，迁移清单必须额外包含：
   `REINDEX DATABASE`（重建全部文本索引）、`ALTER DATABASE … REFRESH COLLATION VERSION`
   以及**唯一约束语义复核**，并在 S3-1 的真实副本上逐项留证。
3. ~~`§3.3` 这条发现应作为独立风险项写回 `AiMcpIntegration.md` §18~~ —— **已落实**
   （§18 风险 8）。
4. **§14.1 的 12 个配置项本轮只落地 4 个**（`AI_SOURCE_ENABLED`、`AI_EMBEDDING_ENABLED`、
   `MCP_ENABLED`、`SOURCE_STORAGE_ROOT`）。其余 8 项随**使用它们的阶段**一起落地，
   避免出现没有任何读取者的死配置 —— 这一点与 §14.1「配置必须同步」的诉求不冲突，
   因为尚未落地的项也没有任何代码在等它们。

---

## 6. 回滚与清理

### 6.1 本轮的生产影响：零

不改运行中的 db 镜像、不动 `exampracticesystem_pgdata` 卷、不产生 AI 迁移；
`docker-compose.yml` 只新增 4 个默认 `false` 的变量，即使重建容器行为也不变。
**回滚 = 什么都不用做**（或 `git revert` 本分支提交，二者都不触及数据）。

### 6.2 配置项的回滚语义

三个功能开关默认 `false`，是 §14.2「应用回滚通过关闭三个功能开关完成」的载体。
`SOURCE_STORAGE_ROOT` 目前**没有任何读取者**，原文卷在 P1 随功能一起挂载
（现在不挂卷，免得建出无人管理的宿主目录）。

### 6.3 测试环境的清理

```bash
bash scripts/ai_test_env.sh down    # 停容器，**保留卷**（本轮结束时即处于此状态）
bash scripts/ai_test_env.sh reset   # 停容器 + 只删测试卷 + 重建（全新空库）
```

卷删除前必过 `assert_volume_name`，不匹配即拒。

### 6.4 生产侧复核（2026-09-23 实测）

见 §3.8：生产三容器全程 Up 10 小时、`main` 仍在 `f6b47cd`、两个卷都在、生产库无宿主端口。

---

## 7. 本轮改动文件清单

### 7.1 已完成提交（`1e058e0`）

| 文件 | 类型 | 说明 |
|---|---|---|
| `scripts/ai_p0_pgvector_precheck.sh` | 新增 | 跨底座接管 + 扩展/维度预检（§3.1～3.3） |
| `docs/requirements/AiFoundationProgress.md` | 新增 | 本台账 |
| `docs/requirements/AiMcpIntegration.md` | 修改 | §18 风险 8（静默排序语义变化） |

### 7.2 P0 基础设施（本轮，提交 `5d4a64b`）

| 文件 | 类型 | 说明 |
|---|---|---|
| `docker-compose.ai-test.yml` | 新增 | 隔离 pgvector 测试库（独立项目/卷/容器/回环端口/摘要固定镜像） |
| `scripts/ai_test_env.sh` | 新增 | 测试库入口 + 三层守卫（`100755`） |
| `scripts/ai_migration_drill.sh` | 新增 | 迁移与降级演练，四条判据（`100755`） |
| `backend/tests/ai/__init__.py` | 新增 | 测试包说明 |
| `backend/tests/ai/guard.py` | 新增 | AC-AI-03 隔离守卫（库目标 + 存储根） |
| `backend/tests/ai/storage.py` | 新增 | 文件存储临时根 + 断言式清理 |
| `backend/tests/ai/test_isolation_guard.py` | 新增 | 19 项，含全部负路径 |
| `backend/tests/ai/test_storage_temp_root.py` | 新增 | 9 项，含"删不掉必须报错" |
| `backend/tests/ai/test_ai_test_env_live.py` | 新增 | 7 项 8 用例，需 `AI_TEST_DATABASE_URL`，默认跳过 |
| `backend/app/core/config.py` | 修改 | 新增 4 个配置项（三个开关默认 `false`） |
| `.env.example` | 修改 | 同步上述 4 项并注明"不得置 true" |
| `docker-compose.yml` | 修改 | backend 服务传递上述 4 项 |
| `docs/DEVELOPMENT.md` | 修改 | 新增「2026-09-23 AI 基础建设 P0」一节 |

---

### 7.3 生产底座等效镜像（本轮）

| 文件 | 类型 | 说明 |
|---|---|---|
| `docker/pgvector-pg16-alpine/Dockerfile` | 新增 | 多阶段：alpine 底座编译 pgvector 0.8.6，产物拷进**同一个**干净底座 |
| `docker/pgvector-pg16-alpine/build.sh` | 新增 | 取源码 + 校验 sha256 + 构建 + 镜像内自检 + 写构建清单（`--provenance=false` 保证镜像 ID 恒定） |
| `docker/pgvector-pg16-alpine/.gitignore` | 新增 | 忽略构建时取回的源码包（不入库） |
| `scripts/pg_base_image_ab.sh` | 新增 | 底座镜像 vs 候选镜像的兼容与排序语义 A/B 对照（源库只读） |
| `.gitignore` | 修改 | 忽略 `.docker-build/` 构建中间产物 |
| `docs/DEVELOPMENT.md` | 修改 | 新增「2026-09-23 生产 db 底座选型」一节 |
| `docs/requirements/AiMcpIntegration.md` | 修改 | §19 状态与 §20 变更记录同步 |
| `docs/requirements/AiFoundationProgress.md` | 修改 | 新增 §3.10、改写 §5、§9.1 与文件清单 |

### 7.4 P1 资料库与文本抽取（本轮）

| 文件 | 类型 | 说明 |
|---|---|---|
| `backend/alembic/versions/031_ai_source_library.py` | 新增 | §5 五张表；循环外键用 `use_alter` 延后建；`downgrade()` 完全对称 |
| `backend/app/models/source_document.py` | 新增 | `SourceDocument` + `SourceDocumentVersion`，含状态枚举的 `CheckConstraint` |
| `backend/app/models/source_chunk.py` | 新增 | 文本块；`locator` 用 `JSONB().with_variant(JSON(), "sqlite")` 以便 sqlite 车道建表 |
| `backend/app/models/ai_job.py` | 新增 | 任务队列表；`AI_JOB_ACTIVE_STATUSES` 由状态/终态两组常量推导 |
| `backend/app/models/bank_source_version.py` | 新增 | 题库↔资料版本绑定（复合主键） |
| `backend/app/models/__init__.py` | 修改 | 注册五张新表 |
| `backend/app/services/source_storage.py` | 新增 | 内容寻址、三重校验、OOXML 成员校验、ZIP 炸弹检查、原子写入与自愈 |
| `backend/app/services/source_extract.py` | 新增 | PDF/DOCX 抽取（带 locator）、结构探针、§6.3 分块、归一化内容哈希 |
| `backend/app/services/ai_jobs.py` | 新增 | `SKIP LOCKED` 领取、心跳回收、独立事务、`JobOutcome` 状态由计数推导 |
| `backend/app/services/source_documents.py` | 新增 | 版本登记与去重、chunk 落库（保留未变化行的 ID）、绑定、`extract` 任务体 |
| `backend/app/services/upload_limits.py` | 修改 | 抽取期超限码并入 413 口径（`_TOO_LARGE_CODES`） |
| `backend/app/schemas/source_document.py` | 新增 | §11.1 的响应模型 |
| `backend/app/api/v1/source_documents.py` | 新增 | 10 个端点（§11.1 资料库子集 + 两个补充的读接口） |
| `backend/app/api/v1/__init__.py` | 修改 | 注册路由 |
| `backend/app/core/config.py` | 修改 | 新增 `SOURCE_MAX_PAGES` |
| `backend/pyproject.toml` / `uv.lock` | 修改 | 新增 `pypdf==6.19.0` |
| `backend/tests/ai/fixtures.py` | 新增 | 手写最小 PDF/DOCX 构造器、`UploadFile` 构造器、内存库会话 |
| `backend/tests/ai/sqlite_compat.py` | 新增 | 只把 SQLite 方言的 `BigInteger` 渲染成 `INTEGER`，使 `bigint PK` 在 sqlite 车道可自增 |
| `backend/tests/ai/test_source_storage.py` | 新增 | 三重校验负路径、路径安全、落盘语义 |
| `backend/tests/ai/test_source_extract.py` | 新增 | 抽取、探针、分块、文本归一化 |
| `backend/tests/ai/test_ai_jobs.py` | 新增 | 队列状态机与失败隔离（不依赖 PostgreSQL） |
| `backend/tests/ai/test_ai_jobs_live.py` | 新增 | **真库**用例：并发领取、`SKIP LOCKED`、心跳回收、时区往返、失败隔离、迁移产物存在性 |
| `backend/tests/ai/test_source_documents_api.py` | 新增 | REST 契约：正路径、五类负路径、绑定整体替换语义、路由与"仅管理员"约束 |
| `frontend/src/pages/admin/AdminSourceLibrary.vue` | 新增 | 「AI 资料库」页面：上传/版本/回退/真实进度/分块 locator/题库绑定 |
| `frontend/src/router/index.ts` | 修改 | 新增 `/admin/source-library`（`requiresAdmin`） |
| `frontend/src/App.vue` | 修改 | 后台菜单新增「AI 资料库」 |
| `.env.example` | 修改 | 新增 `SOURCE_MAX_PAGES` |
| `docs/requirements/AiMcpIntegration.md` | 修改 | §11.1 标注 P1 已实现项与校验分工、§11.2 标注页面已实现、§19 状态、§20 变更记录 |
| `docs/requirements/AiFoundationProgress.md` | 修改 | 新增 §3.11、§7.4，改写 §4 AC 映射与 §9.2 |

---

### 7.5 AC-AI-02 收口（本轮）

| 文件 | 类型 | 说明 |
|---|---|---|
| `backend/alembic/versions/032_ai_enable_pgvector_extension.py` | 新增 | `create extension if not exists vector`；**`downgrade()` 有意留空**（§14.2）；单独开 revision 而不并进 `031`，避免同版本号不同内容让已建库「说谎」 |
| `backend/app/core/features.py` | 新增 | AI 功能开关的应用层闸门：503 + `FEATURE_DISABLED`，附「为何用依赖层而非不注册路由」「为何 503 而非 403」的取舍说明 |
| `backend/app/api/v1/source_documents.py` | 修改 | 路由挂上 router 级 `dependencies=[Depends(require_ai_source_enabled)]` |
| `backend/tests/ai/test_source_documents_api.py` | 修改 | `setUp` 打开 `AI_SOURCE_ENABLED`；新增 `FeatureGateTests`；新增「每条路由都挂了闸门」的逐条断言 |
| `frontend/src/pages/admin/AdminSourceLibrary.vue` | 修改 | 识别 `503 / FEATURE_DISABLED`，改渲染一条说明并停轮询，不再当报错弹窗 |
| `scripts/ai_switch_off_smoke.sh` | 新增 | **AC-AI-02 的可重放实测**：空库 + 开关全 `false` 起应用，验主流程、表与扩展保留、闸门拦截 |
| `scripts/ai_migration_drill.sh` | 修改 | 去掉「手工预装扩展」——它会把「迁移到底建不建扩展」遮住；改为先确认没有、再由迁移建出，并让判据 b 实测 `032` 的空操作降级不删扩展 |
| `docs/requirements/AiMcpIntegration.md` | 修改 | §14.2 标注扩展的创建者已落到迁移、§16.1 的 AC-AI-02 判通过、§19 状态、§20 变更记录 |
| `docs/DEVELOPMENT.md` | 修改 | 新增本轮的迁移、闸门、实测口径与发布顺序约束 |
| `docs/requirements/AiFoundationProgress.md` | 修改 | 新增 §3.12、§7.5，改写 §4 的 AC-AI-01/02 行、§9.1 与 §9.2 |

---

### 7.6 P2 embedding 与检索（本轮）

| 文件 | 性质 |
|---|---|
| `backend/alembic/versions/033_ai_embedding_tables.py` | 新增：`embedding_profiles` / `chunk_embeddings` + HNSW（原生 SQL）+ 部分唯一索引 |
| `backend/app/models/embedding.py` | 新增：`HalfVector` 类型、`EmbeddingProfile` / `ChunkEmbedding`、向量字面量守卫（公开函数供服务层预校验） |
| `backend/app/models/__init__.py` | 修改：注册两个新模型 |
| `backend/app/services/ai_embedding.py` | 新增：llama.cpp（OpenAI 兼容）客户端 + 可用性闸门 + 重试分型 |
| `backend/app/services/ai_search.py` | 新增：keyword / semantic / hybrid、RRF、快照交集、降级与计时 |
| `backend/app/services/ai_indexing.py` | 新增：profile 创建/激活、向量写入（按批提交）、重建、`process_index` |
| `backend/app/core/config.py` | 修改：§14.1 六个 `EMBEDDING_*` 配置项 |
| `.env.example` / `docker-compose.yml` | 修改：同批六项（三处同步的另外两处，第三处为 `docs/DEVELOPMENT.md`） |
| `backend/tests/ai/test_ai_embedding.py` / `test_ai_search.py` / `test_ai_indexing.py` / `test_ai_search_live.py` | 新增：26 + 36 + 21 项（SQLite/契约）与 19 项真库用例 |
| `docs/DEVELOPMENT.md`、`requirements/AiMcpIntegration.md`、本台账 | 修改：文档同步 |

### 7.7 P3 MCP 只读面（本轮）

| 文件 | 性质 |
|---|---|
| `backend/alembic/versions/034_ai_mcp_tokens.py` | 新增：`mcp_access_tokens` / `mcp_audit_events`（哈希存储 + 白名单字段 + `SET NULL` 弱关联） |
| `backend/app/models/mcp_token.py` | 新增：令牌/审计模型、生成与哈希工具、naive/aware 归一化 |
| `backend/app/services/ai_mcp_tokens.py` | 新增：创建/校验/撤销/审计写入 |
| `backend/app/services/ai_mcp_tools.py` | 新增：四个只读工具的业务实现 |
| `backend/app/api/mcp.py` | 新增：`POST /mcp`（手写最小 JSON-RPC Streamable HTTP） |
| `backend/app/api/v1/mcp_tokens.py` | 新增：令牌管理 REST（管理员 + 闸门） |
| `backend/app/core/features.py` | 修改：`require_mcp_enabled` 闸门 |
| `backend/app/main.py` / `app/api/v1/__init__.py` | 修改：注册路由 |
| `backend/tests/ai/test_ai_mcp_tokens.py` / `test_ai_mcp_tools.py` / `test_mcp_endpoint.py` / `test_ai_mcp_live.py` | 新增：20 + 24 + 20 项（SQLite/契约）与 12 项真库用例 |
| `frontend/src/pages/admin/AdminMcpAccess.vue` / `router/index.ts` / `App.vue` | 新增/修改：MCP 访问页与菜单 |
| `docs/DEVELOPMENT.md`、`requirements/AiMcpIntegration.md`、本台账 | 修改：文档同步 |

### 7.8 审计整改（本轮，Q51～Q58；§3.16）

| 文件 | 性质 |
|---|---|
| `docker-compose.yml` | 修改：`source_documents` 独立具名卷（挂载点与 `SOURCE_STORAGE_ROOT` 同源插值）；新增 `worker` 服务（`ai-worker` profile、同镜像、同原件卷、`restart: unless-stopped`） |
| `scripts/ai_compose_assert.sh` | 新增：断言**渲染后**的生效配置（挂载存在/类型/顶层声明/与 db 卷不重叠/存在 `app.ai_worker` 消费者） |
| `scripts/ai_switch_off_smoke.sh` | 修改：收尾增加原件卷断言 |
| `backend/alembic/versions/035_ai_job_warnings.py` | 新增：`ai_jobs.warnings`（JSON） |
| `backend/app/ai_worker.py` | 新增：`JobDispatcher`（按 `job_type` 分派）、抽取后按开关/profile/在途去重排索引、`drain_queue` / `run_forever` / 信号处理 / `--once` 入口 |
| `backend/app/services/ai_jobs.py` | 修改：`supervise_heartbeat`（独立会话守护线程，30s 一跳）、`execute_claimed`/`run_worker` 可选注入、`finish()` 落 warnings |
| `backend/app/models/ai_job.py` / `app/schemas/source_document.py` | 修改：`warnings` 列与 `coerce_warnings`；`AiJobOut.warnings`；`SourceVersionProcessResult.probed_page_or_block_count` |
| `backend/app/services/source_documents.py` | 修改：`assert_content_unowned`、`content_already_exists_error`、`lock_document_row`、`_translate_integrity_error`；复用按 `document_id` 判定 |
| `backend/app/services/ai_search.py` | 修改：`retrievable_version_ids`、`_versions_missing_vectors`（逐版本/逐块覆盖）、`bank_source_state` 口径 |
| `backend/app/services/ai_indexing.py` | 修改：`ProfileCoverage` / `profile_coverage`（含 `text_hash` 新鲜度）、`activate_profile` 启用闸门；`process_index` 转发 `config`/`embedder` |
| `backend/app/services/ai_mcp_tools.py` | 修改：`read_source_chunks` 委托 `bank_source_state()` |
| `backend/app/services/ai_mcp_tokens.py` / `app/api/mcp.py` | 修改：`ANONYMOUS_TOKEN_PREFIX`；`arguments` 形状错误与未知方法补 `denied` 审计 |
| `backend/app/api/v1/source_documents.py` | 修改：建资料前查归属；`process`/`reindex` 只跑探针 |
| `backend/tests/ai/test_ai_worker.py` | 新增：分派、抽取→索引衔接、心跳、warnings 落库、入口点 |
| `backend/tests/ai/test_source_documents_live.py` | 新增（真库）：并发取号、摘锁后的冲突翻译、跨资料同内容拒绝、同资料复用、约束存在性、记账式清理自证 |
| `backend/tests/ai/test_source_documents_api.py` / `test_ai_search.py` / `test_ai_indexing.py` / `test_ai_mcp_tools.py` / `test_mcp_endpoint.py` / `test_ai_search_live.py` | 修改：Q53/Q54/Q57/Q55/Q56 的验收用例与口径更新 |
| `frontend/src/pages/admin/AdminSourceLibrary.vue` | 修改：任务提示面板（`ai_jobs.warnings`）与探针数展示 |
| `docs/requirements/FutureImprovements.md` / `AiMcpIntegration.md` / `DEVELOPMENT.md` / 本台账 | 修改：Q51～Q58 结论回填、设计口径与运维说明 |

## 8. 证据位置与复现命令

### 8.1 复现

```bash
cd /home/aster/projects/ExamPracticeSystem

# 隔离测试库：起 / 查 / 停（停不影响卷）
bash scripts/ai_test_env.sh up
bash scripts/ai_test_env.sh status
bash scripts/ai_test_env.sh down

# 迁移与降级演练（自带 reset，会自动重建全新空库）
bash scripts/ai_migration_drill.sh

# AC-AI-02 实测：开关全 false 起应用，验主流程、表/扩展保留、闸门拦截
# （自带 reset；会占用 127.0.0.1:18080，可用 AI_SMOKE_PORT 覆盖）
# 收尾会跑 ai_compose_assert.sh —— 原件卷断言
bash scripts/ai_switch_off_smoke.sh

# Q51/Q52 的生效配置断言（只读不写；需要能跑 docker compose config）
bash scripts/ai_compose_assert.sh

# AI 测试包（2026-09-24 三轮整改基线：默认 664 passed / 23 skipped / 189 subtests）
cd backend
DATABASE_URL=… SECRET_KEY=… ADMIN_PASSWORD=… \
  .venv/bin/python -m pytest tests/ai -q
# 注入隔离库后：420 passed / 0 skipped / 92 subtests —— 含全部真库用例（P2 19 + P3 12 +
# 三轮整改新增），租约失效 / 并发入队互斥 / 并发新建零孤儿 / 失租业务写入被拒 /
# aborted 事务后审计仍可写都在真库上验
AI_TEST_DATABASE_URL="$(bash ../scripts/ai_test_env.sh url)" \
  DATABASE_URL=… SECRET_KEY=… ADMIN_PASSWORD=… \
  .venv/bin/python -m pytest tests/ai -q

# AC-AI-36 自主恢复演练（真实 uvicorn + 断线注入；自动起停服务与桩）
# 需先跑过 ai_fullchain_drill.sh 生成演练资料（title=演练资料A 的 ready 版本）
DATABASE_URL="$(bash ../scripts/ai_test_env.sh url)" SECRET_KEY=… ADMIN_PASSWORD=… \
  .venv/bin/python ../scripts/mcp_agent_recovery_drill.py \
  --archive-dir /tmp/recovery-drill-1 --port 18100

# AC-AI-14 容量基线（自动造数 10k 资料 / 100k chunks、测量、清理；
# --seed-only 只造数不清；--skip-seed 复用已有数据集；--keep-data 保留数据）
DATABASE_URL="$(bash ../scripts/ai_test_env.sh url)" SECRET_KEY=… ADMIN_PASSWORD=… \
  .venv/bin/python ../scripts/ai_capacity_baseline.py --archive-dir /tmp/capacity-baseline
```

⚠️ `AI_TEST_DATABASE_URL` 只能取自 `bash scripts/ai_test_env.sh url`：测试库口令与
业务库不同，手写成 `exam:exam` 会在连上之后报 `password authentication failed`
（而那一刻所有真库用例会**成片失败**，看起来像是代码坏了）。

⚠️ 真库车道的清理必须是**记账式**（记录用例自己创建的 document id）。
原件是内容寻址的：漏掉一行，下一次跑到同一份内容就会撞上 `SOURCE_CONTENT_ALREADY_EXISTS`，
错误信息指向 Q54 的功能，实际是测试没扫干净。`test_source_documents_live.py` 里
带一条"清理必须真的清干净"的自证用例。

生产底座等效镜像：

```bash
# 构建（首次会下载并校验源码包；之后可离线重复构建）
bash docker/pgvector-pg16-alpine/build.sh

# 与生产底座做 A/B（源库只读，脚本自带清理与容器列表复原自检）
bash scripts/pg_base_image_ab.sh
```

⚠️ 该镜像**尚未被任何 compose 引用**，构建它不会影响运行中的服务。

> ⚠️ 后端门禁前必须 export `DATABASE_URL` / `SECRET_KEY` / `ADMIN_PASSWORD`
> （见 §3.9），否则 collection 阶段就因 Settings 校验失败而整批报错。

### 8.2 原始日志（仓库外归档）

`~/acceptance-archive/exam-system/2026-09-25-ai-eighth-fix/`（第八轮整改，§3.33）

- `gate-ruff.log`（**独立退出码 rc 0**，Q83 的修复后新证据）/
  `gate-compileall.log`（rc 0，与 ruff 分开归档）
- `gate-pytest-default.log`（**661 passed / 101 skipped / 185 subtests**）← 横向比较用这个
- `gate-unittest.log`（**Ran 758 — OK (99 skipped)**）
- `gate-migration-drill.log`（**DRILL PASSED**，head `039`）
- `gate-ai-upgrade.log` / `gate-migration-lanes.log`（**4 passed**）
- `gate-pytest-ai-live.log`（注入隔离库：**739 passed / 23 skipped / 222 subtests**）
- `harness-fullchain-drill.log`（全链路演练 **DRILL PASSED**，重建 harness 种子产物）
- `harness-mcp-live.log` + `mcp-harness/mcp-agent-live-report.json`
  （MCP harness 真实 HTTP 实测 **16 项 PASS**，Q84 标记令牌与定向清理实证）

> 第七轮的**原始**归档（含 Ruff 3 F401 的失败日志）在
> `~/acceptance-archive/exam-system/2026-09-24-ai-seventh-fix/`，**未覆盖**；
> Q83 的对账关系见 §3.31 更正记录。

`~/acceptance-archive/exam-system/2026-09-23-ai-p0/`（预检，§3.1～3.3）

- `ai-p0-precheck.log`（提交版脚本实跑）
- `ai-p0-precheck-firstrun.log`（守卫假阳性的那一次，留作案底）
- `collate-probe.log`（§3.3 排序对比）
- `p0-compat-probe.firstrun.sh`、`README.md`

`~/acceptance-archive/exam-system/2026-09-23-ai-p0-infra/`（本轮，§3.4～3.8）

- `capture.sh` / `capture-default.sh` —— 产出下面各日志的脚本本身
- `ai-test-env-status.log`（隔离校验 + `docker compose ps`）
- `ai-migration-drill.log`（`DRILL PASSED`）
- `gate-pytest-ai.log`（`35 passed`）
- `gate-pytest-full.log`（注入 live 环境：279 / 23 / 97）
- `gate-pytest-default.log`（默认口径：271 / 31 / 97）← **横向比较用这个**
- `gate-unittest-full.log` / `gate-unittest-default.log`（298 OK）
- `gate-ruff.log` / `gate-compileall.log` / `gate-frontend-typecheck.log` / `gate-frontend-vitest.log`
- `prod-untouched.log`（生产侧零影响复核）
- `ai-test-env-down.log`（收敛测试库，保留卷）

- `~/acceptance-archive/exam-system/2026-09-23-pg-base-image/`（生产底座等效镜像，§3.10）

- `build.log`（干净构建；含导出摘要与镜像内自检）
- `build-firstrun-ldd-falsefail.log`（首跑：我用 `ldd` 做自检导致的**假失败**，留作案底）
- `ab-compat.log`（`A/B PASSED` 全量输出）
- `inspect-image.log` / `inspect-image.sh`（镜像内制品布局采集）
- `pgvector-image-manifest.json`（底座摘要 / 源码 sha256 / 镜像 ID / config 摘要）

`~/acceptance-archive/exam-system/2026-09-23-ai-audit-fix/`（本轮审计整改，§3.16；12 份原始输出）

- `gate-pytest-default.log`（**566 passed / 79 skipped / 148 subtests**）← 横向比较用这个
- `gate-pytest-live.log`（注入隔离库：**378 passed / 83 subtests**）
- `gate-unittest-default.log`（**Ran 641 — OK (skipped=77)**）
- `gate-ruff.log` / `gate-compileall.log`
- `gate-frontend-typecheck.log` / `gate-frontend-vitest.log` / `gate-frontend-build.log`
- `ai-compose-assert.log`（`COMPOSE ASSERT PASSED`）
- `ai-migration-drill.log`（`DRILL PASSED`，head `035`）
- `ai-switch-off-smoke.log`（`SMOKE PASSED`，含原件卷断言）

全部 12 条命令退出码为 0。
- `gate-pytest.log` / `gate-unittest.log` / `gate-ruff.log` / `gate-compileall.log` /
  `gate-bash-syntax.log`（本轮门禁复跑：pytest 271/31/97、unittest 298 OK(29 skipped)、
  ruff 全绿、compileall rc 0、新脚本 `bash -n` 通过）

`~/acceptance-archive/exam-system/2026-09-24-mcp-agent-live/`（MCP Agent 实测，§3.27）

- `mcp-agent-live-report.json`（T1～T10 共 15 项判定的机读报告，全 `ok:true`）
- `uvicorn-main.log` / `uvicorn-disabled.log`（第 2 轮失败现场归档保留的 uvicorn 日志副本；成功轮已清理 /tmp 现场）

`~/acceptance-archive/exam-system/2026-09-24-mcp-agent-free/`（MCP 自由接入实测，§3.28）

- `agent_report.md`（外部 Agent 视角报告：题库识别/能力判定/检索过程/引用/结论）
- `agent_trace.jsonl`（10 次 RPC 的逐行请求/响应留痕）
- `uvicorn-main.log`（会话 keeper 起的服务端日志副本）

`~/acceptance-archive/exam-system/2026-09-26-ai-ninth-fix/`（第九轮审计整改，§3.34）

- `gate-ruff.log` / `gate-compileall.log`（首轮 rc0；`*-final.log` 为含 harness 脚本改动的复跑，均 rc0）
- `gate-pytest-default.log`（**666 passed / 104 skipped / 185 subtests**）← 横向比较用这个
- `gate-unittest.log`（**OK (skipped=102)**）
- `gate-migration-drill.log`（**DRILL PASSED**，head `040`：空库 upgrade / downgrade -1 / 再 upgrade）
- `gate-ai-upgrade.log`（隔离测试库 `upgrade head` → 040）
- `gate-pytest-ai-live.log`（注入隔离库：首轮 2 failed——Q89 用例空页断言依赖锁竞争顺序、Q90 用例错误信封路径写错，均已修；`*-retry.log` 复跑 **747 passed / 23 skipped / 222 subtests**，tests/ai 真库 12 项全绿）
- `gate-migration-lanes.log`（**4 passed**：`014→head`、`023→head`，含 031/032/039/040）
- `harness-fullchain-drill.log`（DRILL PASSED，rc0）
- `harness-mcp-live.log`（首轮：守卫拒生产库目标 rc=3——门禁脚本漏覆盖 DATABASE_URL；`harness-mcp-live-retry.log`/`harness-mcp-live-final.log` 为修复后复跑，**22 项 PASS** 含 T11 真实 HTTP 断线续跑）
- `mcp-harness/mcp-agent-live-report.json`（T1～T11f 22 项机读报告，全 `ok:true`；`audit_resume` 为 Q92 六步断线续跑证据）
- `mcp-harness/uvicorn-main.log`（首轮失败现场保留：harness 守卫拒绝 + 一次 ClientDisconnect 500）

`~/acceptance-archive/exam-system/2026-09-28-ai-tenth-fix/`（第十轮审计整改，§3.35）

- `gate-ruff.log` / `gate-compileall.log`（均 rc0，compileall 含 scripts）
- `gate-pytest-default.log`（**666 passed / 108 skipped / 185 subtests**）← 横向比较用这个
- `gate-unittest.log`（**OK (skipped=106)**）
- `gate-migration-drill.log`（**DRILL PASSED**，head `040`）
- `gate-ai-upgrade.log`（隔离测试库 `upgrade head` → 040）
- `gate-pytest-ai-live.log`（注入隔离库：**751 passed / 23 skipped / 222 subtests**，tests/ai 真库 16 项全绿——含 Q93/Q94/Q95 新增 4 项）
- `gate-migration-lanes.log`（**4 passed**：`014→head`、`023→head`）
- `harness-fullchain-drill.log`（DRILL PASSED，rc0）
- `harness-mcp-live.log`（**22 项 PASS**，T11 真实 HTTP 断线续跑复跑不回退）
- `mcp-harness/mcp-agent-live-report.json`（T1～T11f 22 项机读报告，全 `ok:true`）

`~/acceptance-archive/exam-system/2026-09-28-ai-eleventh-fix/`（第十一轮审计整改，§3.36）

- `gate-ruff.log` / `gate-compileall.log`（均 rc0，compileall 含 scripts）
- `gate-pytest-default.log` ← 横向比较用这个
- `gate-unittest.log`
- `gate-migration-drill.log`（**DRILL PASSED**，head `040`）
- `gate-ai-upgrade.log`（隔离测试库 `upgrade head` → 040）
- `gate-pytest-ai-live.log`（注入隔离库：tests/ai 真库 **17 项全绿**——新增 Q96 三分支用例）
- `gate-migration-lanes.log`（**4 passed**：`014→head`、`023→head`）
- `harness-fullchain-drill.log`（DRILL PASSED，rc0）
- `harness-mcp-live.log`（**22 项 PASS**，T11 真实 HTTP 断线续跑复跑不回退）
- `mcp-harness/mcp-agent-live-report.json`（T1～T11f 22 项机读报告，全 `ok:true`）

`~/acceptance-archive/exam-system/2026-09-29-ai-twelfth-fix/`（第十二轮审计整改，§3.37）

- `gate-ruff.log` / `gate-compileall.log`（均 rc0，compileall 含 scripts）
- `gate-pytest-default.log` ← 横向比较用这个
- `gate-unittest.log`
- `gate-migration-drill.log`（**DRILL PASSED**，head `040`）
- `gate-ai-upgrade.log`（隔离测试库 `upgrade head` → 040）
- `gate-pytest-ai-live.log`（注入隔离库：tests/ai 真库 **18 项全绿**——新增 Q97 三场景屏障用例）
- `gate-migration-lanes.log`（**4 passed**：`014→head`、`023→head`）
- `harness-fullchain-drill.log`（DRILL PASSED，rc0）
- `harness-mcp-live.log`（**22 项 PASS**，T11 真实 HTTP 断线续跑复跑不回退）
- `mcp-harness/mcp-agent-live-report.json`（T1～T11f 22 项机读报告，全 `ok:true`）

`~/acceptance-archive/exam-system/2026-09-29-ai-twelfth-fix2/`（验收证据限度收口，§3.38）

- `gate-ruff.log` / `gate-compileall.log`（均 rc0，compileall 含 scripts）
- `gate-pytest-default.log` ← 横向比较用这个
- `gate-unittest.log`
- `gate-migration-drill.log`（**DRILL PASSED**，head `040`）
- `gate-ai-upgrade.log`（隔离测试库 `upgrade head` → 040）
- `gate-pytest-ai-live.log`（注入隔离库：tests/ai 真库 **18 项全绿**——场景 3 升级双题反向移库精确断言）
- `gate-migration-lanes.log`（**4 passed**：`014→head`、`023→head`）
- `harness-fullchain-drill.log`（DRILL PASSED，rc0）
- `harness-mcp-live.log`（**22 项 PASS**，T11 真实 HTTP 断线续跑复跑不回退）
- `mcp-harness/mcp-agent-live-report.json`（T1～T11f 22 项机读报告，全 `ok:true`）

**仓库内文档为权威口径**；归档日志用于追溯原始输出。

---

## 9. 未完成与下一步

### 9.1 P0 遗留（都有明确前置，不是"忘了做"）

| 项 | 前置 / 状态 |
|---|---|
| AC-AI-01 后半句「现有题目和成绩数据不变化」 | S3-1 拿到线上 014 备份副本后，在 §3.1 的同一套流程上补证 |
| AC-AI-02「关开关后仍可运行」 | **已完成**（§3.12）：`scripts/ai_switch_off_smoke.sh` 通过 —— 开关全 `false` 起应用、主流程可用、表与扩展保留，且关掉 `AI_SOURCE_ENABLED` 时资料库整块接口确实被拦住 |
| ~~生产 db 底座选型~~ | **已完成**（§3.10、§5.1）：选定「自建 Alpine 等效镜像」并以 A/B 证明排序语义一致 |
| 等效镜像**接线到 compose** | 属**发布变更**，与 AI 迁移一起、在 R11-S3 之后走；届时需在真实副本上复跑 A/B |
| S3-1 真实副本上的 A/B 复跑 | 拿到线上 014 副本后跑 `scripts/pg_base_image_ab.sh`（合成数据只能证语义等价） |

### 9.2 P1（已完成）

`source_documents` / `source_document_versions` / `bank_source_versions` / `source_chunks` /
`ai_jobs` 五张表、安全文件存储、PDF/DOCX 抽取、分块、管理侧 REST API 与真实进度页 ——
对应 AC-AI-04～08，**均已实现并有自动化测试**（§3.11）。P1 产出了首个 AI 迁移
（`031`），并由 §3.12 的收入补齐了 `032`（建 `vector` 扩展）与功能开关闸门，
**AC-AI-02 至此判通过**。

P1 之后仍未做（有明确前置，不是"忘了做"）：

| 项 | 前置 / 说明 |
|---|---|
| 等效镜像接线到 compose | 属**发布变更**，与 AI 迁移一起、在 R11-S3 之后走。⚠️ `032` 已把它变成**硬前置**：`032` 需要底座自带 pgvector 制品，换镜像必须与 AI 迁移同批且**先换镜像** |
| `frontend/e2e/` 的核心业务用例 | 沿用既有缺口（Q27），P1 只补了组件/契约级测试 |
| `source_access_log` / `mcp_tokens` / `chunk_embeddings` 等表 | 属 P2 及以后 |

### 9.3 需要外部输入

- 远端 llama.cpp embedding 服务的 **base URL** 与**实测维度**（AC-AI-09 / §18 风险 3）。
  维度不是"标称 2560"就算数，必须有探针实测结果才能允许写索引。
  P2 服务层（§3.13）已把"探针不过就不写索引"做成机制，拿到地址后接上即可验。
- **AC-AI-14 的容量基线**：**已于 2026-09-29 执行（§3.39）**——10,000 资料 / 100,000 chunks
  隔离库数据集，semantic 检索部分 P95 15.93ms（阈值 500ms）；复现命令见 §8.1。
  ⚠️ 基线是**合成随机向量 + 隔离库单机**口径：真实生产数据量下的表现、以及真实
  llama.cpp 模型延迟（AC-AI-09）仍需外部输入后复测。

### 9.4 运维提醒

**本分支已推送到 Gitea，机器外已有备份。** 2026-09-23 由 SSH 改回 **HTTPS + 账号密码**：

| 项 | 值 |
|---|---|
| `origin` | `https://git.asterz.top:16666/aster/ExamPracticeSystem.git` |
| 认证 | 账号密码，存于 Windows 凭据管理器，由 GCM（`~/.local/bin/gcm.exe`）提供 |
| 已推送 | `main` = `f6b47cd`、`feature/ai-foundation` = `ab8bddb`（P3；本轮 Q51～Q58 整改的起点，均已用 `ls-remote` 复核） |

曾试过 SSH（`ssh://git@git.asterz.top:2222/…`），因公钥未在 Gitea 注册而放弃；
如需改回，公钥为 `ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIN+AJRlfmmGV46FHMqlFaIMSX48qRbcXKkdA+Mbq5Erq aster@Beelink`。

⚠️ GCM 在认证被拒时会执行 `credential reject`，把条目从 Windows 凭据管理器**直接删掉**；
若哪天 push 突然要求重新输入账号密码，就是这个原因。

⚠️ 曾尝试用 `credential.https://git.asterz.top:16666.helper=store` 给该主机单独挂明文助手，
**实测不生效**：通用 `credential.helper`（GCM）先被尝试并给出了答案，git 拿到用户名+密码后就停止，
URL 级 helper 根本没被调用（撤掉通用 helper 后才被调用，说明语法本身有效）。
故该键已移除，认证统一走 GCM。

⚠️ GCM 报 `Failed to authenticate user` 时，兜底用 `git -c credential.helper=store push`
（读 `~/.git-credentials`）。另外 `if git push | tail -2; then` 取的是 `tail` 的退出码 ——
必须 `set -o pipefail` 并用 `ls-remote` 复核，否则推失败也会报成功。

### 9.5 审计整改之后的剩余项（2026-09-23，§3.16）

Q51～Q58 已全部代码侧关闭；**下列各项明确不在本轮范围**，其中多数需要外部输入或属发布变更：

| 项 | 类型 | 说明 |
|---|---|---|
| 经 Nginx + 内部 CA 的 HTTPS 暴露 | 部署侧 | compose 未接线；与「内部 HTTPS」这项 AC 相关，须在部署方案确定后做 |
| 真实 Embedding 服务实测 | 外部输入 | 缺 llama.cpp base URL 与**实测**维度 ⇒ **AC-AI-09 不判通过**（探针从未对过真服务） |
| 容量基线（10,000 资料 / ≥100k chunks，P95 < 500ms） | 外部输入 | AC-AI-14，机制就绪但数据集与测量未执行 |
| P4 审计运行工具与 run 快照收窄 | 后续阶段 | AC-AI-20 的完整判定属 P4；查询侧的覆盖判定已按热路径代价选型（§3.16 坑 4） |
| `epcs-postgres-pgvector:16-alpine-0.8.6` 接线 compose | **发布变更** | 须与 AI 迁移同批、在 R11-S3 之后；`032` 已把它变成硬前置 |

生产库与生产容器在整轮整改中**零连接、零写入**：本轮只改代码、Compose 配置与文档，
实测全部发生在隔离测试库（`127.0.0.1:55436`）与一次性临时目录里。


### 9.6 第二轮审计待办（2026-09-24）

Q59～Q63 的代码侧整改与 Q64 的判据修订已于 2026-09-24 完成（§3.18）。
下列各项明确**不在本轮**，与 §9.5 的清单一致：双 worker 故障注入的全链路复验、
内部 HTTPS、真实 Embedding 实测（AC-AI-09）、容量基线（AC-AI-14）、
P4 真实 Agent 验收（AC-AI-20）、等效 pgvector 底座接线（发布变更）。

### 9.7 第三轮审计待办（2026-09-24）

Q65～Q69 已按 [AiFoundationThirdAuditReport.md](AiFoundationThirdAuditReport.md) §5 的顺序处理完毕
（§3.20）：业务写入租约、跨型冲突 409 + 执行层忙碌守卫、HTTP 竞态错误 422、
匿名审计白名单化、aborted 事务审计兜底，门禁全绿。
下列各项明确**不在本轮**，与 §9.5 的清单一致：双 worker 故障注入的全链路复验、
内部 HTTPS、真实 Embedding 实测（AC-AI-09）、容量基线（AC-AI-14）、
P4 真实 Agent 验收（AC-AI-20）、等效 pgvector 底座接线（发布变更）。
生产 AI 开关继续保持 false。

### 9.8 第四轮审计待办（2026-09-24）

Q70（租约核验与业务提交的原子性）和 Q71（交接窗口 reindex 的 409 语义）**已于同日整改落地（§3.22）**：持锁核验 `assert_leased(lock=True)` + 失败落账先回滚再持锁重验；`_resolve_existing()` 先查硬冲突后判同族复用。真库双连接用例覆盖核验后接管与双在途窗口。AC-AI-08 的完整判定余下前提为双 worker 全链路故障注入演练（启用侧）；生产三个 AI 开关保持 `false`。

### 9.9 第五轮审计结论（2026-09-24）

Q70/Q71 指定整改经 [AiFoundationFifthAuditReport.md](AiFoundationFifthAuditReport.md) 静态复核与施工归档日志核对，代码侧维持已关闭；本轮无新增高置信度代码问题。下一步完成 AC-AI-08 双 worker 全链路故障注入，再按 §9.5 处理真实模型、容量及部署前置；三个 AI 开关继续保持 `false`。

### 9.10 全链路演练完成后的剩余项（2026-09-24）

AC-AI-08 的双 worker 全链路演练已记录 10 项 PASS（§3.24；完整覆盖判定随后由 §3.25 调整为暂缓）。其余待办与 §9.5 一致且**均需外部输入或属发布变更**：真实 Embedding 实测（AC-AI-09，缺 llama.cpp base URL 与实测维度）、容量基线（AC-AI-14）、经 Nginx + 内部 CA 的内部 HTTPS、`epcs-postgres-pgvector:16-alpine-0.8.6` 接线 compose（与 AI 迁移同批，R11-S3 之后）、P4 真实 Agent 验收（AC-AI-20）。生产三个 AI 开关保持 `false`。

### 9.11 本轮复评后的推进顺序（2026-09-24）

先修 Q72 的直接入口零连接隔离守卫和全表拨过期范围，再按 Q73 将持锁/非持锁冻结路径改为确定性且有超时的两项独立演练，按 Q74 保留 FAIL 日志；只在隔离测试库补齐证据后恢复 AC-AI-03/08 的无保留判定。主线 R11-S3 的外部验收仍依 [R11S3AcceptancePlan.md](R11S3AcceptancePlan.md) 独立推进。之后获取真实 llama.cpp 输入并做 AC-AI-09/14 实测，再在 R11-S3 签收后安排 AI 合并、pgvector 底座接线、内部 HTTPS 和 P4～P6。详见 [本轮评估](AiFoundationRoundAssessment.md)。

**（2026-09-24 更新）Q72～Q74 已整改落地（§3.26）：AC-AI-03/08 已恢复无保留判定。** 剩余待办与 §9.5 一致且均需外部输入或属发布变更：真实 Embedding 实测（AC-AI-09）、容量基线（AC-AI-14）、内部 HTTPS、pgvector 底座接线（与 AI 迁移同批，R11-S3 之后）、P4 真实 Agent 验收（AC-AI-20）；主线 R11-S3 外部验收（S3-1/2/3/5）独立推进。生产三个 AI 开关保持 `false`。

### 9.12 第七轮审计后的 P4 待办（2026-09-24）

依 [AiFoundationSeventhAuditReport.md](AiFoundationSeventhAuditReport.md) 先修 Q75 的 PostgreSQL 统计与 Q76 的快照检索，再修 Q77 的服务端游标/真实计数、Q78 的并发幂等与原样重放、Q79 的候选 after/before 校验。用隔离 PostgreSQL 完成完整 P4 写链与真实 HTTP 复验，逐项恢复 AC-AI-21～28 判定。按 Q80 同步更新 `docs/DEVELOPMENT.md` 中 P3 只读/旧 head 的工程说明；按 Q81 限定 MCP 实测驱动的测试库数据清理范围。主线 R11-S3、真实 Embedding、容量、HTTPS 与 pgvector 发布接线仍按既有计划推进；生产 AI 开关继续保持 `false`。

### 9.13 第八轮审计后的 P4 待办（2026-09-25）

依 [AiFoundationEighthAuditReport.md](AiFoundationEighthAuditReport.md) 先修 Q82 的丢页续跑和 Q83 的 Ruff 门禁/证据，再修 Q84 的精确清理、Q85 的嵌套候选结构及 Q87 的题目范围快照；Q86 的有界统计纳入容量基线。用隔离 PostgreSQL 和真实 HTTP 故障注入复验后逐项恢复 AC-AI-21～28/36 的判定。P5 审核开发在候选结构与快照语义收口后继续；R11-S3、真实模型、容量、HTTPS 和 pgvector 发布接线按原计划推进，生产 AI 开关继续关闭。

**（2026-09-25 更新）Q82～Q87 已整改落地（§3.33）**：确认制游标 + finish 重放（真库故障注入）、Ruff 证据更正（§3.31）、属主标记清理（真库用例）、嵌套结构校验、PG 聚合统计、快照分母冻结（真库用例）。判定权在审计方；Q86 的容量基线仍归 AC-AI-14（未执行项）。

### 9.14 第九轮审计后的 P4 待办（2026-09-26）

依 [AiFoundationNinthAuditReport.md](AiFoundationNinthAuditReport.md) 先修 Q88/Q89 的终态门控和同 run 并发游标，再修 Q90 的失败事务、Q91 的题目成员范围；最后按 Q92 做真实 HTTP 断线重连与 AC-AI-36 Agent 续跑。隔离 PostgreSQL 应补终态取页、双连接不同 limit、错误收尾游标不变和低 ID 题移入用例。Q86 的大量批次容量基线仍归 AC-AI-14；P5 审核在 P4 边界收口后衔接。生产 AI 开关保持关闭，主线 R11-S3 前置不变。

**（2026-09-26 更新）Q88～Q92 已按指定顺序整改落地（§3.34）**：终态取页门控（RUN_CLOSED）、`FOR UPDATE` 并发行锁、finish 只读校验先于赋值 + MCP 错误路径回滚、成员快照（迁移 `040`）、harness T11 真实 HTTP 断线续跑六步取证（22 项 PASS）。门禁归档 `2026-09-26-ai-ninth-fix` 全绿（pytest 666/104/185、注入 747/23/222、head 040）。判定权在审计方：P4 整体判定、AC-AI-36 真实 Agent 续跑待复验；Q86 容量基线仍归 AC-AI-14；下一步 P5 审核衔接。生产 AI 开关保持关闭，主线 R11-S3 前置不变。

### 9.15 第十轮审计后的 P4 待办（2026-09-28）

依 [AiFoundationTenthAuditReport.md](AiFoundationTenthAuditReport.md) 先修 Q93/Q94，让取页、候选提交与收尾共用 run 状态的事务边界，并以双连接屏障覆盖两种提交顺序；再修 Q95 的启动成员/总数同一快照，补 COUNT 与成员插入间移库用例。复核 T11 HTTP 断线链后逐项判定 P4；AC-AI-36 的真实 Agent 自主恢复、AC-AI-14 的容量基线及 P5 审核仍按既有阶段推进。生产 AI 开关继续关闭，R11-S3 前置不变。

**（2026-09-28 更新）Q93～Q95 已按指定顺序整改落地（§3.35）**：取页/收尾/候选提交统一到 `_lock_run`（run 行 FOR UPDATE）事务边界、锁后重检状态；启动快照单语句化、总数从成员行派生（无新迁移，head 保持 040）；真库新增 4 项双连接/并发用例（时序 A/B、提交-收尾串行化、并发移库快照一致性）。T11 断线链复跑不回退（harness 22 项 PASS）。判定权在审计方：P4 逐条判定、AC-AI-36 真实 Agent 续跑待复验；Q86 容量基线仍归 AC-AI-14；下一步 P5 审核衔接。生产 AI 开关保持关闭，主线 R11-S3 前置不变。

### 9.16 第十一轮审计后的 P4 待办（2026-09-28）

依 [AiFoundationEleventhAuditReport.md](AiFoundationEleventhAuditReport.md) 先修 Q96，将惰性过期纳入 run 锁或带当前状态/活动时间条件的更新，防止旧读覆盖 completed/新活动；再按 Q97 以确定性双连接屏障复核 Q93～Q95 的两种提交顺序与题目成员集合。完成后逐项判定 P4。AC-AI-36 真实 Agent 自主续跑、AC-AI-14 容量基线及 P5 审核仍单独推进；生产 AI 开关保持关闭，R11-S3 前置不变。

**（2026-09-28 更新）Q96 已代码侧关闭、Q97 已补证（§3.36）**：惰性过期改条件 UPDATE（锁外路径不再覆盖并发终态/活动更新，真库三分支用例）；并发用例全部改确定性交错（`pg_blocking_pids` 锁等待观测 + 事件屏障 + 两种获锁顺序 + 线程异常收集 + 移库账目）。门禁归档 `2026-09-28-ai-eleventh-fix` 全绿（pytest 默认 666/109/185、注入 752/23/222、tests/ai 真库 17 项、head 040、harness 22 项 PASS）。判定权在审计方：P4 逐条判定、AC-AI-36 真实 Agent 续跑待复验；Q86 容量基线仍归 AC-AI-14；下一步 P5 审核衔接。生产 AI 开关保持关闭，主线 R11-S3 前置不变。

### 9.17 第十二轮审计后的 P4 待办（2026-09-29）

依 [AiFoundationTwelfthAuditReport.md](AiFoundationTwelfthAuditReport.md) 补 Q97 的启动快照双连接可控时序：分别让移库提交落在成员 `INSERT … SELECT` 前、后，逐次核对精确成员 ID、冻结总数与上界；将锁等待观测绑定预期会话 PID。完成后对 AC-AI-21～28 逐条签收。AC-AI-36 真实 Agent 自主续跑、AC-AI-14 容量基线、P5 审核及 R11-S3 外部发布验收继续独立推进；生产 AI 开关保持关闭。

**（2026-09-29 更新）Q97 启动快照缺口已按补证判据补齐（§3.37）**：锁等待观测升级双身份绑定（`expected_blocker_pid` 持锁方 PID + `blocked_table` 目标表未授予锁），Q93/Q94 四处调用点全部绑定持锁方 PID；新增三场景确定性双连接屏障用例——移库提交分别落在成员 INSERT…SELECT **前**（精确等于移库后快照 {93001}）、**后**（并发事务横跨 start_run，成员保持启动快照 {93001,93005}）、**语句中**（成员必为某一个完整快照，语句级快照原子性），总数/上界从成员行派生逐项相等，线程零异常且不卡死。门禁归档 `2026-09-29-ai-twelfth-fix` 全绿。判定权在审计方：对 AC-AI-21～28 逐条签收、AC-AI-36 真实 Agent 续跑待复验；Q86 容量基线仍归 AC-AI-14。生产 AI 开关保持关闭，主线 R11-S3 前置不变。

### 9.18 第十二轮整改验收后续（2026-09-29）

Q97 验收结论及独立门禁见 [AiFoundationTwelfthFixAcceptanceReport.md](AiFoundationTwelfthFixAcceptanceReport.md)。下一步按 `AiMcpIntegration.md` 的 AC-AI-21～28 对 P4 能力逐条签收；AC-AI-36 真实 Agent 自主恢复、AC-AI-14 容量基线与 P5 审核另行取证。生产 AI 开关保持关闭，R11-S3 外部发布验收独立推进。

**（2026-09-29 更新）验收证据限度已收口（§3.38）**：场景 3 按验收 §3 建议升级为双题反向移库精确断言（93005 移出 + 93999 移入），多题并发变动下的无混合快照有独立确定性证据，门禁归档 `2026-09-29-ai-twelfth-fix2` 全绿。判定权在审计方：AC-AI-21～28 逐条签收、AC-AI-36 真实 Agent 续跑待复验；Q86 容量基线仍归 AC-AI-14。生产 AI 开关保持关闭，主线 R11-S3 前置不变。
