# AI 资料库与 MCP 接入实施计划

> - 文档版本：1.0
> - 文档状态：P0/P1 已实现，P2 服务层与 P3 只读面已实现；发布前置和后续阶段待完成（独立分支 `feature/ai-foundation`）
> - 任务等级：L3（跨后端、前端、数据库、部署与外部 Agent）
> - 最后更新：2026-10-23
> - 适用范围：`backend/`、`frontend/`、`docker-compose.yml`、`docs/`
> - 关联规范：`AGENTS.md`、`docs/DEVELOPMENT.md`、`docs/requirements/ExamPracticeSystem.md`

---

## 1. 文档目的

本计划用于为考试练习系统增加受控的 AI 辅助能力，主要解决：

1. 批量检查指定题库中的格式、结构、语言及事实问题。
2. 根据题库绑定的原文，为缺失解析的题目生成解析。
3. 核对已有解析，发现与原文不符或依据不足时提出修订建议。
4. 通过 MCP 将资料读取、题目读取、检索、校验和候选提交能力提供给 Codex、OpenCode 等外部 Agent。
5. 所有 AI 结果进入审核区，只有管理员确认后才能修改正式题库。

本文件是该功能的施工基线。实施 Agent 必须按阶段施工、执行门禁并同步本文“当前进度”和“变更记录”，不得仅依据聊天记录自行扩展范围。

### 1.1 施工授权与施工位置（2026-09-22）

本节是本计划**唯一**的授权记录。在此之前，本文件只完成规划；R11-S3 发布验收期间本文整体冻结。

- **授权来源**：2026-09-22 项目所有者 aster 明确指示——“AI 侧接入的基础能力部分并不影响现在项目正常运行，先开始推进 AI 能力基础建设”，并要求 AI 施工不得干扰正在进行的 R11-S3 发布外部验收。
- **施工位置**：独立分支 `feature/ai-foundation`，从 `main` 的 `277466c` 切出。**不在 `main` 上施工 AI**。
- **冻结边界**：`main`（发布线）保持 R11-S3 的既有冻结项不变，Alembic head 保持 `030`。`R11S3AcceptancePlan.md` §5 的「不做：任何 AI 接入相关工作」对发布线继续有效；在发布线上做 S3-1～S3-5 演练与取证时不得切到本分支。
- **迁移边界**：AI 迁移只在本分支产生新的 Alembic revision（`030` 之后）。把本分支合回 `main` 之前，必须先完成 R11-S3 的外部验收并具名签字；合并即意味着 `main` 的 head 前移，届时**必须重新导出发布包**——已归档的 `4b49a99` 基线包只对 `main` 的冻结内容有效。
- **未解锁项**：§19「当前结论」继续有效；三个 AI 功能开关在 P6 全部 AC 通过前不得在生产启用。P0～P2 的成果只在分支与本机隔离环境上验证，不进入发布候选。

---

## 2. 已确认的产品决策

### 2.1 总体方案

采用“系统资料与检索能力 + MCP + 外部 Agent + 人工审核”的架构：

```text
管理员上传 PDF/DOCX
        │
        ▼
系统保存原件 → 抽取文本 → 分块 → 调用 Embedding → pgvector
        │                                      │
        └──────────── MCP 受控读取/检索 ───────┘
                              │
                              ▼
                    Codex / OpenCode 等 Agent
                              │
                              ▼
                    提交纠错或解析候选建议
                              │
                              ▼
                       管理员审核与确认
                              │
                              ▼
                           正式题库
```

- 系统不内置生成式模型，不在系统内重新实现对话 Agent 或多轮编排。
- 外部 Agent 使用其自身配置的生成式模型完成阅读、推理、纠错和解析生成。
- 系统负责资料存储、文本抽取、Embedding、检索、权限、确定性校验、候选暂存和人工审核。
- MCP 不得提供正式题库直接写入、删除或审批工具。

### 2.2 数据保存原则

系统必须同时保存以下三层数据：

1. **原始文件**：PDF/DOCX 原件，是事实依据和重新处理的输入。
2. **抽取文本**：带页码、段落号、表格位置和版本信息的文本块，是 Agent 阅读及人工复核的主要数据。
3. **向量索引**：文本块对应的 Embedding，仅用于检索加速，可以删除和重建。

禁止只保存向量。向量不具备可读性，不能用于人工复核、精确引用或模型切换后的重建。

### 2.3 模型调用原则

- Embedding 模型由系统统一调用，外部 Agent 不直接生成、上传或读取向量。
- 初始目标模型为 llama.cpp 部署的 `Qwen3-Embedding-4B-f16.gguf`。
- llama.cpp 仅在内网提供 Embeddings HTTP API，不对普通前端用户或公网开放。
- 文档入库时由后台 worker 批量生成文档向量。
- Agent 调用检索工具时，由系统生成查询向量并完成数据库检索。
- 模型不可用时允许关键词检索降级，但必须在响应中返回 `degraded=true`。

### 2.4 审核原则

- AI、Agent 和规则程序的所有修改都先形成候选建议。
- 即使只是首尾空格、异常连续空白等确定性问题，也必须经管理员审核。
- 支持单项接受、编辑后接受、驳回及有限批量接受。
- 审批时必须检查题目自 Agent 读取后是否被其他用户修改，禁止静默覆盖。
- 正式题库更新只影响未来的练习和考试；既有考试会话及历史成绩快照保持不变。

---

## 3. 范围与非目标

### 3.1 第一阶段范围

- 管理员上传和管理文本型 PDF、DOCX 原文。
- 资料版本、文件哈希、文本抽取、分块和处理状态。
- 题库绑定一个或多个原文版本。
- llama.cpp Embedding 和 PostgreSQL pgvector 检索。
- 关键词、语义及混合检索。
- 远程 Streamable HTTP MCP 服务及独立访问令牌。
- 题库分页审计、断点继续和进度统计。
- 格式、结构、语言、事实、答案和解析候选建议。
- 管理员审核页面及题目级来源引用。
- Codex、OpenCode 的真实端到端验收。

### 3.2 第一阶段非目标

- 扫描件 OCR、图片理解、公式视觉识别。
- 网页抓取、互联网搜索、外部图床或自动下载 URL。
- 自动生成全新题目。
- 自动组卷或自动评分逻辑变更。
- 无人审核自动修改正式题库。
- 将生成式模型、Agent 会话或推理状态托管到本系统。
- 将 MCP 或 llama.cpp 服务暴露到公网。

---

## 4. 现有系统衔接点

当前系统已有：

- `questions`：题型、题干、选项、答案、标签、题库和 Markdown 解析。
- `question_banks.source_config`：未形成完整业务链路的 JSON 字段，不能承担多资料、多版本和引用关系。
- CSV/XLSX/TXT/DOCX 导入和 Word 规则解析。
- 选择题答案与 options 的确定性完整性校验。
- 知识补充的人工审批流程。
- PostgreSQL、FastAPI、Vue 3 和 Docker Compose 部署。

本模块应复用题目写入校验和缓存失效服务，但不得将 AI 候选塞入 `knowledge_supplements`：知识补充是用户贡献内容，AI 候选还需要资料版本、引用、题目基线哈希、批次、风险和幂等状态，语义不同。

---

## 5. 数据模型

字段名可在实现时按仓库现有命名风格微调，但表的职责、约束和状态不得改变。

### 5.1 `source_documents`

表示一份逻辑资料，不直接保存某次上传的二进制。

| 字段 | 类型 | 说明 |
|---|---|---|
| id | bigint PK | 资料 ID |
| title | varchar(255) | 管理员可编辑标题 |
| description | text nullable | 资料说明 |
| current_version_id | bigint nullable | 当前有效版本；迁移时处理循环外键 |
| created_by | int FK users | 上传管理员 |
| created_at | timestamptz | 创建时间 |
| updated_at | timestamptz | 修改时间 |

### 5.2 `source_document_versions`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | bigint PK | 版本 ID |
| document_id | bigint FK | 逻辑资料 |
| version_number | int | 资料内递增版本号 |
| original_filename | varchar(255) | 原文件名，仅展示 |
| storage_key | varchar(500) UNIQUE | 服务端生成的内容寻址存储键 |
| sha256 | char(64) | 原文件哈希 |
| mime_type | varchar(100) | 仅允许受支持类型 |
| byte_size | bigint | 文件大小 |
| status | varchar(20) | `uploaded/extracting/indexing/ready/failed/stale` |
| extracted_char_count | bigint | 已抽取字符数 |
| page_or_block_count | int | PDF 页数或 DOCX 逻辑块数 |
| error_code | varchar(100) nullable | 结构化失败代码 |
| error_message | text nullable | 不包含原文正文的错误摘要 |
| created_by | int FK users | 上传管理员 |
| created_at | timestamptz | 创建时间 |
| ready_at | timestamptz nullable | 完成时间 |

约束：

- `(document_id, version_number)` 唯一。
- 同一文件哈希重复上传时返回已有版本信息，不重复保存文件和向量。
- 旧版本只允许停用或标记过期，不物理覆盖；被题目引用时禁止删除。

### 5.3 `bank_source_versions`

| 字段 | 类型 | 说明 |
|---|---|---|
| bank_id | int FK | 题库 ID |
| source_version_id | bigint FK | 原文版本 ID |
| is_active | boolean | 是否参与该题库检索 |
| priority | int | 同等相关度时的资料优先级 |
| created_by | int FK users | 绑定管理员 |
| created_at | timestamptz | 绑定时间 |

`(bank_id, source_version_id)` 唯一。检索只能使用当前题库绑定且 `is_active=true`、版本状态为 `ready` 的资料。

### 5.4 `source_chunks`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | bigint PK | 文本块 ID |
| source_version_id | bigint FK | 所属资料版本 |
| ordinal | int | 版本内稳定顺序 |
| content | text | 原文文本 |
| content_hash | char(64) | 落库正文的**逐字** SHA-256（Q122；检索所需宽度/空白规范化须独立实现，不得复用本哈希） |
| locator | jsonb | 页码、段落号、表格号、单元格等定位 |
| char_count | int | 字符数 |
| created_at | timestamptz | 创建时间 |

`(source_version_id, ordinal)` 唯一。引用必须指向 chunk ID 和资料版本，不能只保存易变化的文件名或页码字符串。

### 5.5 `embedding_profiles` 与 `chunk_embeddings`

`embedding_profiles` 保存：提供方、模型名、模型文件指纹、维度、距离算法、查询模板、文档模板、是否当前启用和创建时间。

`chunk_embeddings` 保存：chunk ID、profile ID、文本哈希、向量和生成时间；`(chunk_id, profile_id)` 唯一。

初始实现：

- 启动时调用 llama.cpp 执行探针并校验实际维度，预期为 2560。
- pgvector 使用 `halfvec(2560)`、余弦距离和 HNSW 索引。
- 若实际维度不是 2560，必须将配置/迁移调整为真实维度后重新验收，禁止截断或补零。
- 模型文件、提示模板或维度变化时创建新 profile 并全量重建；完成后原子切换 active profile。
- 旧 profile 至少保留到新索引验收完成，应用回滚不删除旧向量。

> **落地（2026-09-23，Q57）**：`create_profile()` 一律建**未启用**（连 `is_active` 参数都不提供，
> 让"新建即激活"这件事无法被表达）；`rebuild_profile()` **不碰版本状态**（否则老 profile 在新索引
> 验收之前就不可用了）；`activate_profile()` 是唯一的切换入口，且**启用前核验覆盖度**：
> 目标 profile 必须对每个可检索版本的**全部**当前 chunk 都有向量，且 `text_hash` 与
> **当前模板渲染出来的文本**一致，否则抛 `EMBEDDING_PROFILE_INCOMPLETE` 拒绝启用。
> 于是 §5.5 的顺序被机制强制住：**`create_profile()` → `rebuild_profile()` → `activate_profile()`**。
> 覆盖判定的两档精度是刻意的：检索热路径只比向量**条数**（一条带索引的 GROUP BY），
> `text_hash` 新鲜度只在启用这个冷路径上比 —— 详见 `ai_indexing.profile_coverage()` 与
> `ai_search._versions_missing_vectors()` 的文档串。**资料状态也按同一粒度判定**：
> `source_status=ready` 要求该题库绑定的**每一份** ready 资料的**每一条** chunk 都有向量，
> "存在任意一条向量"不构成可检索。

### 5.6 `ai_jobs`

用于 `extract/index/reindex` 长任务，至少包含：任务类型、目标 ID、状态、总单元数、已完成数、失败数、重试次数、领取者、心跳、开始/结束时间和结构化错误。

- 状态：`queued/running/succeeded/partial_failed/failed/cancelled`。
- worker 使用 `FOR UPDATE SKIP LOCKED` 逐条领取。
- 每条任务独立事务；单条失败不得终止整个 worker 轮次。
- 前端只展示服务端真实进度，不使用定时假增长。

> **落地（2026-09-23，Q52/Q53）**：消费者是 `backend/app/ai_worker.py`
> （`python -m app.ai_worker`，`--once` / `--max-jobs` / `--poll-interval` / `--worker-id`），
> Compose 里是 `worker` 服务（`ai-worker` profile，与 backend 同镜像、同配置、同原件卷）。
> `JobDispatcher` 按 `job_type` 分派 `extract` / `index` / `reindex`；**抽取成功后自动排索引任务**，
> 但受三条闸门约束：`AI_EMBEDDING_ENABLED` 为真、存在 active profile、且该版本没有在途索引任务
> （不满足时把原因写进警告而不是硬排一条注定失败的任务）。
> **心跳**：`supervise_heartbeat()` 用**独立会话**的守护线程每 30 秒续期
> （`HEARTBEAT_STALE_SECONDS=300` 留 10× 余量），长任务不会再被当残局回收重做；
> 用独立会话是必须的 —— 任务自己的会话可能长时间持着事务。
> **结构化错误旁边多了一列 `warnings`**（迁移 `035`，JSON）：提示与错误分开，
> 一条"未排索引"的说明不该把任务打成 failed。前端在任务卡片上渲染
> "（N 条提示）"。**正文抽取一律不在 HTTP 请求里做**：`…/process` 与 `…/reindex`
> 只跑廉价探针，响应里给的是 `probed_page_or_block_count`（探针数，不是抽取结果）。

### 5.7 `ai_audit_runs`

一次 Agent 对题库的完整检查记录，保存：

- bank ID、发起令牌/用户、审计范围、状态。
- 启动时的最大 question ID，保证长任务分页边界稳定。
- 启动时可用的 source version ID 列表和 source status。
- 当前游标、已检查数、候选数、疑似问题数、证据不足数、跳过解析数、失败数。
- 创建、最近活动和完成时间。

状态：`running/completed/abandoned/expired`。默认 7 天无活动过期；过期运行只读保留，不接受新候选。

### 5.8 候选与引用

`ai_proposal_batches` 表示一次或多次 MCP 提交形成的审核批次。

`ai_proposal_items` 每行对应一道题的一类建议，至少保存：

- kind：`format_fix/structural_fix/language_fix/factual_fix/answer_fix/generate_explanation/revise_explanation/suspected_issue`。
- question ID、bank ID、读取时的 `base_question_hash`。
- 修改前完整快照、修改后完整候选或疑似问题描述。
- 修改摘要、证据类型、风险标记、确定性校验结果。
- 状态：`pending/accepted/rejected/conflict/invalid`。
- Agent 幂等键、创建时间、审核人、审核意见和审核时间。

`ai_proposal_citations` 保存 proposal item 与 source chunk 的关联、原文摘录及排序。其中 `chunk_content_hash`（迁移 `042`）为提交时从**实际正文**现场取得的逐字 SHA-256 快照，`chunk_content_hash_algo`（迁移 `043`，Q123）记录该快照的**算法身份**（`source_extract.LITERAL_HASH_ALGO`）；旧行该列为 NULL 表示口径不可证明，审批一律拒绝（`CITATION_HASH_LEGACY`）并走驳回重提，**不回填**成当前正文哈希。

`question_source_citations` 保存被接受建议对应的正式题目出处；删除候选批次不能删除正式引用。

题目基线哈希使用以下字段的规范化 JSON 计算 SHA-256：`type/content/options/answer/explanation/tags/bank_id`。审批时重新计算，不一致则返回 `409 QUESTION_CHANGED`。

### 5.9 MCP 令牌与审计

`mcp_access_tokens` 保存令牌前缀、SHA-256 哈希、管理员所有者、scope、过期时间、撤销时间和最后使用时间。令牌使用至少 256 位安全随机数，只在创建时显示一次。

固定 scope：

- `sources:read`
- `questions:read`
- `proposals:write`

`mcp_audit_events` 只记录调用者、工具名、资源 ID、状态、耗时和数据量，不记录令牌、完整原文、完整题目答案或候选正文。

---

## 6. 文件抽取与分块

### 6.1 文件边界

- 第一阶段只接受文本型 `.pdf` 和 `.docx`。
- 沿用现有 `UPLOAD_MAX_BYTES=10 MiB` 和展开内容 50 MiB 上限。
- PDF 最大 2000 页；抽取文本不得超过 50 MiB。
- 文件扩展名、声明 MIME、魔数/容器结构必须同时通过校验。
- 存储键由服务端按 SHA-256 生成，不使用用户文件名拼接磁盘路径。
- 原件保存在独立 Docker named volume，数据库不保存大二进制。

> **落地（2026-09-23，Q51）**：卷名 `source_documents`，**与 `pgdata` 分开**；
> `backend` 与 `worker` 都挂到 `${SOURCE_STORAGE_ROOT:-/data/source_documents}`
> —— 挂载目标与配置项由**同一个变量**插值，所以两者不可能各自漂移。
> `scripts/ai_compose_assert.sh` 把这条要求变成可执行断言，读的是
> `docker compose --profile ai-worker config --format json` 的**渲染结果**（不是文件原文）。
> ⚠️ 备份/恢复必须**成对**做：只恢复数据库会留下指向不存在原件的 `storage_key`，
> 只恢复原件则库里没有版本行。原件键是内容寻址的（只增不改），增量备份安全。
> ⚠️ `docker compose config` **不渲染 profile 门控的服务**：守卫不加 `--profile`
> 会让"worker 也挂了原件卷"这条判断静默失效。

### 6.2 抽取规则

- PDF 按页抽取并保留页码；不跨 PDF 页合并 chunk。
- DOCX 按标题、段落和表格抽取；表格需保留表格号、行列位置。
- 空白页或无法提取文本的扫描页记录 warning；整份资料无有效文本时返回 `SOURCE_TEXT_NOT_FOUND`。
- 首期不调用 OCR，不将乱码或空文本标记为 ready。

### 6.3 分块规则

- 以自然段为优先边界，目标约 1000 个字符。
- 相邻块重叠约 150 个字符。
- 超长段落按句子边界继续拆分；仍超长时才按字符边界拆分。
- 每个 chunk 保留原始顺序、locator 和内容哈希；内容哈希是**落库正文的逐字 SHA-256**（Q122，不折叠宽度/空白，检索规范化独立实现）。
- 文档更新时仅对文本哈希变化的 chunk 重新生成向量；同版本重抽取按正文**逐字比较**刷新（仅全/半角宽度差异也算变化），正文不同才整行换新、chunk ID 保持不动。

> **落地（2026-09-23，Q54/Q57/Q58）**：`chunk_embeddings.text_hash` 是
> **模板渲染之后**的文本哈希（`render_template(profile.document_template, chunk.content)` →
> `text_hash()`），它同时承担两件事：判断"这个 chunk 要不要重算"（§6.3 的增量重算），
> 以及 profile 启用时核验"向量是不是当前模板算出来的"。
> 因此**改 `document_template` 等于改向量语义**，必须新建 profile 并全量重建
> （老 profile 的存量向量不会自动重算，启用核验会当场发现）。
> **内容归属的边界是"一份逻辑资料"**：`uq_source_document_versions_storage_key` 与
> `document_id` 联立意味着"一份内容 ↔ 一个版本行 ↔ 一份资料"，跨资料复用同一份原件在数据模型上
> 没有落脚点，故跨资料同哈希一律结构化拒绝（`SOURCE_CONTENT_ALREADY_EXISTS`，
> 在创建资料**之前**拒绝，不留孤儿资料）；同一资料内重复上传仍是幂等复用（`reused=True`）。
> **版本号并发**：取号前 `SELECT … FOR UPDATE` 锁 `source_documents` 行
> （`lock_document_row()`，只在 PostgreSQL 上发语句），真撞唯一约束时翻成带码冲突
> （`SOURCE_VERSION_CONFLICT` / `SOURCE_CONTENT_ALREADY_EXISTS`）而不是 500，
> 且**不删内容寻址的文件** —— 赢家正引用着同一个文件。

---

## 7. 检索设计

### 7.1 检索模式

支持：

- `keyword`：适合题号、术语、精确短语和无 Embedding 降级。
- `semantic`：使用查询向量进行语义召回。
- `hybrid`：默认模式，将关键词和语义结果使用 Reciprocal Rank Fusion 合并。

查询必须限定 bank ID 和该审计运行快照中的 source version IDs，防止跨题库泄露或引用后来新增的资料。

### 7.2 检索结果

每项返回：

- document ID、source version ID、资料标题。
- chunk ID、页码/段落/表格 locator。
- 有界原文摘录。
- keyword score、semantic score 和最终排序。
- `degraded` 及降级原因。

默认返回 8 项，最大 20 项；不得返回整份文档。Agent 需要更多上下文时再调用 chunk 读取工具。

### 7.3 llama.cpp 调用

- 配置项至少包含 base URL、model ID、expected dimension、batch size、timeout 和最大并发。
- 初始索引批量大小为 8、worker 并发为 1；容量测试后再调整。
- 文档索引采用批量请求，查询向量采用单条请求。
- API 超时、维度错误、响应数量错误或非有限数值均返回结构化错误。
- AI 检索接口不适用普通业务接口 500ms 门禁；必须分别记录 `embedding_ms` 和 `search_ms`，数据库检索部分 P95 应小于 500ms。

---

## 8. 有无原文的能力降级契约

### 8.1 题库 AI 上下文

MCP 的 `get_bank_ai_context` 必须返回：

```json
{
  "bank_id": 12,
  "bank_name": "示例题库",
  "source_status": "none",
  "source_count": 0,
  "ready_source_count": 0,
  "capabilities": {
    "rule_audit": true,
    "language_audit": true,
    "factual_audit": false,
    "generate_explanation": false,
    "revise_explanation": false
  },
  "message": "该题库未绑定原文资料，可以执行格式和结构检查，但不能生成原文解析。"
}
```

`source_status`：

- `none`：没有绑定资料。
- `processing`：已绑定，但抽取或索引尚未完成。
- `ready`：至少一个绑定版本可检索。
- `failed`：所有绑定资料均处理失败。
- `stale`：资料或 Embedding profile 已变化，等待重建。

### 8.2 能力矩阵

| 能力 | `ready` | 无可用原文 |
|---|---:|---:|
| 首尾空格、异常空白、换行和标点检查 | 允许 | 允许 |
| 空选项、重复选项、答案不属于 options 等结构检查 | 允许 | 允许 |
| 错别字、病句、语义含混提示 | 允许 | 允许，但只能标记为疑似问题 |
| 判断知识内容或答案是否与原文一致 | 允许 | 禁止下确定性结论 |
| 生成缺失解析 | 允许 | 禁止 |
| 修订已有解析 | 允许 | 禁止 |
| 保存原文引用 | 允许 | 不适用 |

无原文时不得声称知识点或答案事实错误、不得改变正确答案、不得生成或改写解析、不得伪造来源。Agent 可以提交 `suspected_issue`，但该类型没有正式修改载荷，只供管理员人工处理。

### 8.3 服务端强制防线

不能只依赖提示词：

- 无可用资料时，`search_bank_sources` 返回 `BANK_SOURCE_NOT_CONFIGURED` 或对应处理状态，而不是空结果冒充“没有证据”。
- `generate_explanation`、`revise_explanation`、`factual_fix` 和 `answer_fix` 必须包含至少一个属于本次运行资料快照的有效 citation。
- 无引用的上述候选由 `validate_question_candidate` 和 `submit_audit_proposals` 双重拒绝，错误码为 `SOURCE_CITATION_REQUIRED`。
- `processing/failed/stale` 时仍可做格式和结构审计，但解析计入 `explanations_skipped_source_unavailable`。
- 后续为题库补充资料后必须开始新的审计运行；旧运行不能自动扩大可访问资料范围。

---

## 9. 题目检查规则

### 9.1 服务端确定性检查

在调用 Agent 前由系统完成，至少包括：

- 题干、选项、答案和解析的首尾空白。
- 非代码/非 Markdown 特殊块中的异常连续横向空白。
- 标点前异常空格、重复标点和异常空行。
- 必填字段为空。
- 选择题 options 为空、空选项或重复选项。
- 单选、多选答案为空、重复或不属于 options。
- 判断题答案不符合现有规范。
- 题型与 options/answer 结构明显不一致。

规则程序只报告问题、建议值和字段级 diff，不直接写正式题目。不得无差别折叠 Markdown 代码块、公式或有语义的换行。

### 9.2 Agent 检查

有原文时可检查：

- 题干是否与原文事实一致。
- 正确答案是否能被原文支持。
- 是否存在明显错别字、漏字、歧义或错误表述。
- 已有解析是否正确、是否答非所问、是否缺少关键依据。
- 缺失解析的生成。

无原文时只能检查语言可读性和疑似问题，不得把模型常识作为该题库的正式依据。

### 9.3 解析格式

默认 Markdown：

```markdown
**答案：** A

**解析：** 说明正确答案及其与题干的关系。

**原文依据：** 《资料名称》第 12 页：“对应原文摘录……”
```

- 选择题仅在必要时简述关键干扰项，不要求逐项长篇展开。
- 引用在数据库中必须结构化保存；Markdown 展示不能代替 citation 记录。
- 找不到充分依据时标记 `insufficient_evidence`，不得生成猜测性解析。
- 多份有效原文冲突时标记 `source_conflict`，不得批量接受。

---

## 10. MCP 接口

### 10.1 传输与鉴权

- 使用标准远程 Streamable HTTP，端点 `/mcp`。
- 第一阶段挂载到 FastAPI，但业务实现必须下沉 service，MCP 层不得直接操作 ORM。
- 使用 Bearer MCP 个人访问令牌，不复用浏览器 refresh token。
- 经 Nginx 和内部 CA HTTPS 暴露给局域网 Agent 客户端；禁止明文跨主机传递令牌。
- 不支持公网 Agent 回连；如未来需要，另行评审隧道、OAuth 和数据边界。

### 10.2 最小工具集

> 2026-09-23 落地（P3）：传输为**手写的最小 JSON-RPC Streamable HTTP**
> （`initialize` / `ping` / `tools/list` / `tools/call`，无状态、无 SSE ——
> 决策理由见台账 §3.14：零新依赖、白名单可逐条测试）。P3 实现前四个只读工具；
> ⚠️ `search_bank_sources` / `read_source_chunks` 的输入在 P3 是 **`bank_id`**
> （题库绑定即边界），`run_id` 快照限定属 P4（`ai_audit_runs` 落地后收紧），
> 边界只会更紧不会更松。

#### `resolve_bank`

输入：`name_or_id`。

输出：唯一题库或候选列表。题库名称重名时返回 `ambiguous`，Agent 必须让用户选择，不能自行猜测。

#### `get_bank_ai_context`

输入：`bank_id`。

输出：题库信息、题目数量、source status、绑定资料摘要和 capabilities。

#### `start_bank_audit`

输入：`bank_id`、检查范围、默认 page size（20，最大 50）和可选客户端 resume key。

输出：run ID、题目 ID 上界、资料版本快照、能力及首个游标。相同 resume key 幂等返回原运行。启动时**冻结题目成员快照**（2026-09-26 Q91，迁移 `040` `ai_audit_run_questions`）：此后移入的题目（无论 ID 高低）不在运行范围内，移出/删除的成员由 missing 披露。上界与成员在**同一语句**内取得、总数与上界从成员行派生（2026-09-28 Q95）——冻结总数恒等于成员行数，启动过程不被并发移库穿插出不一致。

#### `get_audit_page`

输入：`run_id`、cursor、limit。

输出：题目 ID、当前题目内容、base hash、已有解析和确定性 rule issues。只能读取运行启动时**成员快照**内的题目。游标为**确认制**（2026-09-25 Q82）：首次传 0；回传上一页 `next_cursor` 表示已处理并索取下一页；响应丢失时重传已知游标幂等重取同一页（`redelivered=true`，进度不动）；倒退越过确认点或跳页拒绝。服务端进度（检查数）只在确认点推进。取页仅对 `running` 状态开放（2026-09-26 Q88）：completed/expired 一律 `RUN_CLOSED`，只读进度走 get_audit_status；取页/收尾/候选提交在**同一 run 行锁**下串行化（2026-09-26 Q89、2026-09-28 Q93），状态判定在**锁后**进行——等锁期间被并发收尾的运行同样 `RUN_CLOSED`；后到者重读已含先到者交付的状态，任一成功响应的 cursor 都不失效。

#### `search_bank_sources`

输入：`run_id`、query、mode、top_k。

输出：限定资料版本内的检索片段和定位。无资料时返回结构化 unavailable 状态。

#### `read_source_chunks`

输入：`run_id`、chunk IDs（一次最多 20）或受限页码范围。

输出：按顺序排列的原文及 locator；禁止任意文件路径读取。

#### `validate_question_candidate`

输入：run ID、question ID、kind、候选内容和 citations。

输出：errors、warnings、risk flags、规范化候选和是否可提交/批量接受。

#### `submit_audit_proposals`

输入：run ID、客户端幂等键、候选数组（一次最多 50）。

输出：逐项 proposal ID、状态和拒绝原因。只写审核暂存表。与取页/收尾共用同一 run 行锁（2026-09-28 Q94）：收尾先提交时新键 `RUN_CLOSED` 且零落库，提交先完成时收尾的最终统计必然包含它；同键幂等重放在运行关闭后仍然可用。

#### `get_audit_status`

输入：run ID。

输出：游标与已确认游标、检查数、快照题目数（启动时冻结）、消失题目数与现存未读数、候选数、疑似问题数、证据不足数、跳过解析数和错误数。

#### `finish_bank_audit`

输入：run ID、最终游标（已确认游标或最后交付游标，后者自动确认）和 Agent 汇总。

输出：服务端核对后的最终统计。快照内仍有未读的现存题目时返回 `AUDIT_INCOMPLETE`，除非显式以 partial 状态结束；运行完成后同游标重试幂等返回原终态（`replayed=true`）。完整性判定先于任何状态赋值（2026-09-26 Q90），工具业务错误路径先回滚再写审计——失败收尾不会改变游标或进度。收尾与取页/候选提交共用同一 run 行锁（2026-09-28 Q93/Q94），状态判定与终态写入全部在锁后进行。

### 10.3 禁止工具

不得暴露：

- 正式题目 create/update/delete。
- proposal approve/reject。
- 原始 SQL、数据库连接或数据库向量读取。
- 任意服务器文件路径或 URL 下载。
- 用户、成绩、密码、令牌及其他无关数据。

OpenAI 官方 MCP 文档建议限制可用工具、为敏感操作保留审批并防范工具内容中的提示注入；本设计以最小工具集、只写暂存区和人工审核落实该边界：<https://developers.openai.com/api/docs/guides/tools-connectors-mcp>。

---

## 11. 管理 REST API 与前端

### 11.1 计划 REST API

所有接口为管理员权限，错误使用 `{detail:{code,message,context}}`：

- `POST /api/v1/source-documents`：上传资料并返回 document/version。**（P1 已实现）**
- `GET /api/v1/source-documents`：分页、状态筛选。**（P1 已实现）**
- `GET /api/v1/source-documents/{id}`：版本、绑定和任务状态。**（P1 已实现）**
- `POST /api/v1/source-documents/{id}/versions`：上传新版本。**（P1 已实现）**
- `POST /api/v1/source-document-versions/{id}/process`：启动抽取及索引。**（P1 已实现抽取）**
- `POST /api/v1/source-document-versions/{id}/reindex`：使用 active profile 重建。
  **（P1 只重跑抽取；P2 接入 embedding 后扩展为按 profile 重建向量）**
- `GET /api/v1/source-document-versions/{id}/chunks`：读取文本块与 locator。
  **（P1 补充实现，供 AC-AI-06 核对"块 → 原件位置"可回溯）**
- `GET /api/v1/ai-jobs/{id}`：真实进度。**（P1 已实现）**
- `PUT /api/v1/banks/{bank_id}/source-versions`：保存题库资料绑定。**（P1 已实现）**
- `GET /api/v1/banks/{bank_id}/source-versions`：读取题库当前绑定。
  **（P1 补充实现 —— `PUT` 是整体替换语义，没有这个读接口前端就只能盲写，
  一次保存会顺手解绑该题库的其他资料）**
- `POST /api/v1/mcp-tokens`：创建令牌并仅返回一次明文。**（P3 已实现）**
- `GET /api/v1/mcp-tokens`、`DELETE /api/v1/mcp-tokens/{id}`：查看和撤销。
  **（P3 已实现；DELETE 是撤销留痕，不物理删除）**
- `GET /api/v1/ai-review/runs`：审计运行列表（含 pending 计数排序）。**（P5 已实现）**
- `GET /api/v1/ai-review/batches?run_id=`：run 内批次列表（item_count/pending_count，
  页面批次筛选下拉数据源）。**（Q103 残余整改新增）**
- `GET /api/v1/ai-review/proposals`：候选列表（run/status/question + Q103 的 bank/batch/kind/风险筛选，
  limit/offset 服务端分页，风险过滤按 JSON cast 文本匹配）。**（P5 已补 run/bank/batch/kind/风险筛选与分页；候选视图带 `batch_id`）**
- `GET /api/v1/ai-review/proposals/{id}`：候选详情（当前值 vs 拟改为 diff、`question_current` 与当前 base hash）。**（P5 已实现）**
- `GET /api/v1/ai-review/citations?question_id=`：题目**正式引用**受控读取（chunk locator/预览），
  区别于候选的暂存引用。**（Q102 整改新增）**
- `POST /api/v1/ai-review/proposals/{id}/decision`：单项决策（decision = accept / accept_edited / reject，
  编辑后接受带 `edited_after`，驳回带 `review_comment`；成功响应带 `citations_copied`、
  `citations_updated` 与 `citations_removed`——Q111 起接受即在同一审批事务内**替换整题引用集合**：
  未使用的旧行删除计 `citations_removed`、同 `(question_id, chunk_id, ordinal)` 行替换计
  `citations_updated`（Q109）、新键插入计 `citations_copied`）。
  **（P5 已实现；与原计划的 accept/reject 两端点合并为一个 decision 端点，语义由 `decision` 字段承载）**
- `POST /api/v1/ai-review/runs/{run_id}/batch-decision`：批量决策（逐项结果数组，部分成功）。
  **（P5 已实现；重复 item ID 入口拒绝 → `DUPLICATE_ITEM_IDS` 422（Q106）；原计划的
  `batches/{id}/items` 分页未单列 —— 候选列表已带 run/batch 筛选）**
- 冲突语义（AC-AI-30）：单项决策遇到 `QUESTION_CHANGED` / `CITATION_STALE`（Q99 引用失效）/
  `CITATION_HASH_MISSING`（Q107 旧候选引用无提交时哈希）/ `CITATION_HASH_LEGACY`（Q123 旧候选
  快照算法身份缺失、口径不可证明）/ `CITATION_EXCERPT_EMPTY` /
  `CITATION_EXCERPT_MISMATCH`（Q110 摘录核验未过）返回 **409** 且不覆盖当前题目内容、
  不写正式引用；`NOT_FOUND` → 404；其余输入错误 → 422。
  **（P5 已实现；`CITATION_STALE` 为 Q99 整改新增，后四码为第十五轮与第二十六轮整改新增）**
- 审核接口**不挂 AI 开关**：历史暂存数据在开关关闭后仍可审核（与 P4「关闭开关只挡新增」口径一致）。**（P5 已实现）**

**上传期与处理期的校验分工**（AC-AI-05 的判定点，P1 实现口径）：超限字节、伪造 MIME、
ZIP 炸弹、非受支持类型、损坏文件、PDF 页数超限都在**上传期**判定并返回 413/422，
且**不落任何数据库行**；「无文本资料」（扫描件）由抽取任务或
`POST …/process` 的完整预检判定，因为正文抽取是耗时的那部分，必须留在带真实进度的任务里。

### 11.2 管理页面

新增独立页面，避免继续扩大现有 `Questions.vue`：

- **AI 资料库**：上传、版本、处理进度、失败重试、题库绑定和索引状态。**（P1 已实现：
  `frontend/src/pages/admin/AdminSourceLibrary.vue`，路由 `/admin/source-library`；
  进度百分比只由服务端真实计数计算，分母为 0 时显示"准备中"而不是编一个进度）**
- **AI 审核**：按题库、批次、kind、风险和状态筛选；字段 diff、原文引用、单项编辑/接受/驳回和安全批量接受。
  **（P5 施工已提交；Q101 数组编辑与 Q103 筛选分页已于第十三轮整改落地——`proposalEdit.ts`
  容器字段 JSON 解析、kind/风险下拉筛选、runs/proposals 双分页、详情弹窗增「当前正式引用」区（Q102）。
  `frontend/src/pages/admin/AdminAiReview.vue`，路由 `/admin/ai-review`；
  runs 表 + proposals 表（多选批量）+ 详情对话框（当前值 vs 拟改为 diff、可编辑字段 textarea）+
  citations 表 + 单项决策 + 驳回意见弹窗；409 `QUESTION_CHANGED`/`CITATION_STALE` 明确提示并刷新列表。
  **Q108/Q110 更新（第十五轮整改）**：题库筛选移到运行列表卡片头部（未选 run 可跨运行查询；
  题库视图隐藏批次下拉、请求不带 run/batch、批量按钮禁用；选中运行行清空题库）；
  候选/正式两个引用表增「原文预览」列；`handleApiError` 覆盖 Q107/Q110 三个新错误码。
  **Q112 更新（第十六轮整改）**：候选请求递增序号守卫——发请求与清空视图都推进序号，
  晚到的旧响应按序号丢弃，不再覆盖当前视图；组件交互用例共 5 项（含 2 项乱序返回））**
- **MCP 访问**：创建、复制一次、查看最后使用和撤销令牌。
- **审阅弹窗的完整题目上下文（2026-10-12，Q127/Q128）**：审阅候选时弹窗**固定展示题目当前完整内容**
  （题型、标签、题干、选项并标注当前正确答案、当前答案、当前解析），字段 diff 退为「本次候选的字段 diff」
  附在其后——不再因为 `after_payload` 只含个别字段而看不到题干。决策文案改为自解释：「接受候选内容」/
  「保存编辑并接受」，弹窗内写明后果（接受 = 写入正式题库 + 落正式引用 + 失效统计缓存；驳回 = 仅关闭候选），
  「接受」模式字段只读、仅「编辑后接受」可编辑，批量按钮标注逐项独立处理。

- **原文定位可读化（2026-10-12 续，Q129）**：引用表格的「定位」列原样 `JSON.stringify` locator
  （docx 多 span 会撑出十几行 JSON），「原文预览」固定取 `content[:200]` 头部截断并配单行省略号——
  摘录落在 chunk 后段时，预览里根本没有被引用的那句话。现改为：定位渲染为可读描述（PDF 页码 /
  DOCX 块区间，按分块器的索引口径换算），预览**以摘录为中心**取窗口并高亮摘录，预览不含摘录时
  显式提示；弹窗加宽以容纳预览。

- **解析来源标记 `[AI生成]`（2026-10-13，迁移 `043`）**：题目新增 `explanation_origin`
  （`'ai'` / `'human'` / NULL）。AI 候选经审批写入解析记 `'ai'`，人工路径（新建/编辑/导入/
  知识补充采纳）记 `'human'`，解析清空记 NULL；`PUT` 为全量提交，按解析正文是否真的变化判定。
  展示覆盖练习、考试、背题、练习记录、错题重做、复习弹窗与管理端列表/查看弹窗、知识补充页
  （`AiOriginTag.vue`：仅 `'ai'` 时渲染）。考试与练习记录读的是不可变快照，因此快照写入时
  一并复制该字段，标记与快照内的解析文本同源。

题库无原文时的目标页面提示应为：“可检查结构和疑似问题；AI 候选仅可修改标签，其他修改请人工编辑题目”。本轮未验证此提示已在页面落地，不能将本节文案修订作为前端实施证据。**Q121 更新（2026-10-04 第二十四轮整改）**：排版豁免机制整体移除后，题干/答案/解析/选项的任何改写均要求有效 citation（`CITATION_REQUIRED_FOR_EVIDENCE`），无原文题库在 AI 流程内可修正的只剩非证据字段（如 `tags`）；原「格式纠错」覆盖的题干排版需求改由管理员在题目编辑页人工处理（见 §11.3 与 §20）。

### 11.3 审批事务

> **2026-10-05 第二十六轮独立审计**：Q122 正文刷新、chunk ID 保持、向量重算及新口径引用失效的指定路径通过；新增 Q123（P1）：旧规范化哈希与新正文逐字哈希可确定性同值，普通/编辑后/批量审批均漏判 `CITATION_STALE`。隔离 PostgreSQL 全量 **818 passed / 23 skipped / 255 subtests**、前端 **102 passed**，Ruff/compileall/type-check 通过，Alembic `042`。 Q122 指定正文刷新关闭，哈希升级引用时效缺口以 Q123 跟踪。独立真库的真实旧摘要在“Ａ”→“A”刷新后与新逐字摘要同值，三条审批路径误接受并落正式题目/引用；从逐字快照初始化的对照正确拒绝。不能把当前 chunk 完整性值与历史候选提交时快照混为同一记录；需算法身份/正文版本及旧候选显式处理，当前新提交不得复制未升级分块的弱摘要。AC-AI-32 完整引用时效不通过；真实浏览器/模型/Agent 与生产开关边界不变。见 [第二十六轮审计报告](AiFoundationTwentySixthAuditReport.md)、台账 §3.68。

> **2026-10-04 第二十五轮整改**：Q122 把正文完整性哈希改为**落库正文逐字 SHA-256**——`source_extract.content_hash_of()` 删除 `_WIDTH_FOLD`/`_WHITESPACE_RUN`/`normalize_for_hash`（检索所需宽度/空白规范化必须独立实现），`source_documents.store_chunks()` 更新判定改为正文逐字比较：宽度差异必写入、同正文零写**不回填**（哈希口径升级的行保持历史值，旧候选"提交时快照"不被改写成当前证据；旧候选引用新正文走驳回重提流程）、locator 单独变化只补定位、正文变化保留 chunk ID。引用时效在锁内与逐字哈希比对，同版本重抽取仅宽度变化即 `CITATION_STALE`。测试：SQLite 哈希契约翻转（`test_hash_is_literal_any_whitespace_or_width_change_counts`）+ 真库 `ChunkRefreshLiteralHashLiveTests`（写入/幂等/ID 稳定/向量刷新、旧哈希不回填）与 `test_citation_stale_after_width_only_refresh_on_postgres`；按审计 §3 补强 `test_no_citation_literal_stem_rewrite_rejected_on_postgres` e) 正例（引用匹配新字面量的 93158、题干与答案同改，审批后题干/答案/正式摘录一致更新）。后端全量 818 passed / 23 skipped / 255 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.67）。

> **2026-10-04 第二十五轮独立审计**：Q121 排版豁免移除通过独立复核并关闭；新增 Q122（P2）：原文哈希仍折叠全角字面量，同版本刷新“Ａ”→“A”时哈希相同，`store_chunks()` 返回 `(0, 0)` 并保留旧正文。本轮无新 P1。隔离 PostgreSQL 全量 **815 passed / 23 skipped / 255 subtests**、前端 **102 passed**，Ruff/compileall/type-check 通过，Alembic `042`。 原始句号路径在 validate/submit、旧候选接受、编辑后接受、批量接受均拒绝且零部分写入；tags 正例和匹配新引用的题干/答案修改及正式引用替换通过。Q122 为既存同版本刷新问题，普通新版本上传不在复现范围；需修订 §6.3 增量刷新与正文完整性哈希契约，既有 locator 与上传期错误验收不受此结论替代。AC-AI-32 的 Q121 指定子项通过，完整证据正确性及整体启用仍按剩余问题/外部验收推进。见 [第二十五轮审计报告](AiFoundationTwentyFifthAuditReport.md)、台账 §3.66。

> **2026-10-04 第二十四轮整改**：Q121 把 `ai_audit` 的排版豁免机制**整体移除**——`_typography_shape()`/`_is_typography_only()`/`_expression_context()` 及全部白名单常量删除，`_changed_evidence_fields()` 简化为「`content` 任何改变即证据变更」（引号内 `好。`→`好`、`a b`→`ab`、全角 `Ａ`→`A` 都是被考察字面量，字符邻居证明不了排版等价），`content` 与 `answer`/`explanation`/`options` 同等要求 citation；无引用候选可修改的只剩 `tags`，无原文题库的纯排版需求由管理员在题目编辑页人工处理（§11.2 文案要求随之收窄（非页面已落地证明））。提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选、批量）继续共用 `_changed_evidence_fields`，检查点在改题/写引用之前，拒绝零部分写入。测试：SQLite `test_literal_stem_rewrites_require_citations_zero_write`（四字面量对，提交/旧候选/编辑后/批量拒绝与零写入 + 带引用正例）、真库 `test_no_citation_literal_stem_rewrite_rejected_on_postgres` 五形态（提交/旧候选接受/编辑后接受/批量拒绝与零部分写入 + 携带 93157 引用的同一改写可暂存对照）；真库双车道 38 passed / 8 subtests、后端全量 814 passed / 23 skipped / 255 subtests（1 条 embedding DNS 环境用例红）、前端 102 passed。判定权在审计方，台账 §3.65。

> **2026-10-04 第二十四轮独立审计**：Q120 指定 `汉?` 路径已拦截；新增 Q121（P1）：题干中引号内的句读、空白与宽度变化仍可被无引用排版白名单放行。专用 PostgreSQL 复现“好。”→“好”后提交与审批均成功，答案 2 和支持旧字面量的正式来源保留。AC-AI-32 与 P5 整体仍不签收，见 [第二十四轮审计报告](AiFoundationTwentyFourthAuditReport.md)。

> **2026-10-04 第二十三轮整改**：Q120 把 ASCII `?`/`!` 的 CJK 断句例外摘出——`ai_audit._expression_context()` 的 CJK 分支改为 `return char in "?!"`，汉字在正则/代码里也是普通字符（`汉?` 量词、`值!` 逻辑非的书写变体），不再当断句丢弃；可忽略句读只剩两条：左邻 CJK 汉字的**全角** `！？`（`什么？`/`对的！`），或全角 `？` 且左邻全角 `）`（`（已修正）？`）。按审计裁决**弃 `？`→`?` 换算正例、保全角句读正例**。提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选、批量）继续共用 `_changed_evidence_fields`，检查点在改题/写引用之前，拒绝零部分写入；正则 `汉?`→`汉` 题干改写两层同源 `CITATION_REQUIRED_FOR_EVIDENCE`。SQLite 白名单表 3 反例翻转/收窄与 `test_cjk_char_regex_quantifier_stem_rewrite_rejected`（validate/submit 拒且 `staged_count=0`、旧候选 accept 与 accept_edited 双拒且零写入）、真库 `test_no_citation_cjk_quantifier_rewrite_rejected_on_postgres` 五形态（提交/旧候选接受/编辑后接受/批量拒绝与零部分写入 + 删全角 `？` 放行且 93156 保留）。全量 814 passed / 23 skipped / 286 subtests、前端 102 passed。判定权在审计方，台账 §3.63。

> **2026-10-04 第二十三轮独立审计**：Q119 指定 `(a)?`、`!(x)` 路径已拦截；新增 Q120（P1）：左邻 CJK 汉字的断句例外使正则 `汉?`→`汉` 仍被无引用排版白名单误放行。专用 PostgreSQL 复现删除 `?` 后提交与审批均成功，旧答案和正式来源保留。AC-AI-32 与 P5 整体仍不签收，见 [第二十三轮审计报告](AiFoundationTwentyThirdAuditReport.md)。
> **2026-10-04 第二十二轮整改**：Q119 把 `！？!?` 判定**翻转为默认保留**，断句装饰例外收窄为两条（左邻 CJK 汉字；字符为全角 `？` 且左邻为全角 `）`）；`!`/`！` 表达式符号邻接集合（`_EXPRESSION_NEIGHBORS`）补入开括号（`!(x)`）；判定改为**基于原字符**（不再先整体宽度折叠），保留字符输出时才 `_fold_width` 折叠——ASCII/全角区别不再被提前抹掉。提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选）继续共用 `_changed_evidence_fields`，检查点在改题/写引用之前，拒绝零部分写入。正则 `(a)?`→`(a)`、逻辑 `!(x)`→`(x)` 题干改写两层同源 `CITATION_REQUIRED_FOR_EVIDENCE`。SQLite 白名单表 3 反例/3 正例 + 专用拒绝用例 + 真库 `test_no_citation_regex_quantifier_rewrite_rejected_on_postgres` 六形态（提交/旧候选接受/编辑后接受/批量拒绝与零部分写入 + 白名单放行且 93155 保留）。全量 812 passed / 23 skipped / 281 subtests、前端 102 passed。判定权在审计方，台账 §3.61。
> **2026-10-04 第二十二轮独立审计**：Q118 指定阶乘反例已拦截，但新增 Q119（P1）：正则量词 `(a)?`→`(a)` 和前置否定 `!(x)`→`(x)` 仍被无引用排版白名单误放行。专用 PostgreSQL 复现无引用删除 `?` 后审批接受、旧答案与旧正式来源保留。AC-AI-32 与 P5 整体仍不签收，见 [第二十二轮审计报告](AiFoundationTwentySecondAuditReport.md)。
> **2026-09-29 独立验收修正**：P5 整体不签收，详见 [P5 验收报告](AiFoundationP5AcceptanceReport.md)。§11.2/§11.3 下方标注的「P5 已实现」是施工记录，不代表验收通过：题目锁定与引用有效性复核缺失（Q98/Q99），跨 run 批量决策、数组编辑、正式引用读取及筛选分页存在 Q100～Q103。合成容量阈值与预设 HTTP 客户端恢复路径通过；真实模型延迟及真实外部 Agent 续跑待补证。生产 AI 开关维持 `false`。
> **2026-10-04 第二十一轮整改**：Q118 给排版白名单的 `！？!?` 补**表达式符号语境**（`ai_audit._expression_context`）——ASCII 字母/数字、任意数字（含非 ASCII `٥` 与上下标 `²`/`₂`）、非 CJK 字母（`α`）邻接即按符号保留；**仅 `!`** 在括号与比较/数学运算符（`) ] } = < > + - * / ^ %`，frozenset）邻接时保守保留（阶乘 `(5)!`、不等号 `(5)!=120`、句中括注后 `！`）；`?` 不套用该规则（括注后的 `（已修正）？` 仍是断句装饰，非对称设计）。提交与审批继续共用 `_changed_evidence_fields`，检查点在改题/写引用之前，拒绝零部分写入。SQLite 白名单表 6 反例/3 正例 + 阶乘复现路径 + 真库 `(5)!` 三形态回归；Q117 真库夹具初始来源改为与题干一致（专用 chunk 93153）。全量 810 passed / 23 skipped / 275 subtests、前端 102 passed。判定权在审计方，台账 §3.59。
> **2026-10-04 第二十一轮独立审计**：Q117 负号/上标指定路径通过，哈希归一化收窄方向合理；新增 Q118（P1）：括号后阶乘 `(5)!` 的 `!` 被排版白名单忽略。真库复现无引用候选删除该符号后仍获接受并继承旧正式来源。AC-AI-32 与 P5 整体不签收，见 [第二十一轮审计报告](AiFoundationTwentyFirstAuditReport.md)。
> **2026-10-03 第二十轮整改**：Q117 把「纯排版」收紧为**安全变换白名单**（`ai_audit._typography_shape`，返回值简化为 `str`）——宽度折叠仅全角 ASCII 变体（U+FF01–U+FF5E→ASCII）；空白按 run 折叠，唯数字间按数值分隔符保留标记（`1 000`≠`1000`）；句读装饰 `。` 仅数字间保留（`0。5`≠`05`）、`！？!?` 仅两侧均非 ASCII 字母/数字时忽略（`n!` 保留）；负号、小数点、千分位、℃、上下标（`²`/`₂`）一律保留语义（`-5°C`≠`5°C`、`2²=4`≠`22=4`、`H₂O`≠`H2O`、`0.5`≠`05`、`1,000`≠`1000`、`20℃`≠`20°C`）。提交与审批继续共用 `_changed_evidence_fields`，检查点在改题/写引用之前，拒绝零部分写入。SQLite 13 例白名单表 + 审计复现路径 + 真库 `-5°C` 三形态回归；全量 807 passed / 23 skipped / 260 subtests、前端 102 passed。判定权在审计方，台账 §3.56。
> **2026-10-03 第二十轮独立审计**：Q116 普通改字/改考点的指定路径通过；新增 Q117（P1）：`_is_typography_only` 误把删除负号和平方上标变化视为纯排版。真库复现无引用 `-5°C`→`5°C` 被接受并保留旧正式来源。AC-AI-32 与 P5 整体不签收，见 [第二十轮审计报告](AiFoundationTwentiethAuditReport.md)。
> **2026-10-01 第十九轮整改**：Q116 将 `content` 按**潜在事实字段**纳入同源证据判定——无引用候选仅允许服务端可机械判定的**纯排版变换**（`_is_typography_only`：`NFKC` 折叠 + 去空白/标点后「信息字符序列」与「数字串切分」完全一致，`S*` 符号保留拦截 `=`→`*`），其余题干变化与 `answer`/`explanation`/`options` 同等要求 citation；提交侧 `_validate_item` 与审批侧 `decide_proposal`（accept 取载荷、accept_edited 取终稿）复用 `_changed_evidence_fields`，普通接受/编辑后接受/批量/旧候选同源复拦、拒绝零部分写入。SQLite 五路径 + 真库三形态回归，全量 804 passed / 23 skipped / 247 subtests、前端 102 passed。判定权在审计方，台账 §3.54。
> **2026-10-01 第十九轮独立审计**：Q115 答案/解析/选项指定路径通过；新增 Q116（P1）：无引用 `format_fix` 可实质改变 `content` 的考点并继承旧正式来源。AC-AI-32 与 P5 整体不签收，见 [第十九轮审计报告](AiFoundationNineteenthAuditReport.md)。
> **2026-10-01 第十八轮整改**：Q115 两层同源证据规则——提交侧 `_validate_item` 与审批侧 `decide_proposal` 复用同一判定 `_changed_evidence_fields`：无引用候选改动 `answer`/`explanation`/`options`（按 after 与当前题值实际不等判定）即 `CITATION_REQUIRED_FOR_EVIDENCE`；`accept_edited` 按 `edited_after` 终稿重判；拒绝时题目与正式引用零部分写入，批量 SAVEPOINT 逐项隔离。SQLite 4 项 + 真库 A→B 全链回归。判定权在审计方，台账 §3.52。
> **2026-09-30 第十八轮独立审计**：Q113/Q114 指定场景通过；新增 Q115（P1）：无引用 `format_fix` 经普通接受或编辑后接受改答案 B，却保留支持旧答案 A 的正式来源。AC-AI-32 与 P5 整体不签收，见 [第十八轮审计报告](AiFoundationEighteenthAuditReport.md)。
> **2026-09-30 第十七轮整改**：Q113 引用继承规则——无引用非事实候选（格式/结构/语言）接受保留原正式引用集合（零写入），事实/答案/解析类强制携带 citation 仍按当前依据集合整组替换；Q114 `loadBatches` 递增序号守卫（含清空运行失效），运行列表同原则补 `runsRequestSeq` 守卫。判定权在审计方，台账 §3.50。
> **2026-09-30 第十七轮独立审计**：Q111 换 chunk 整组替换与 Q112 候选请求乱序守卫指定路径通过；新增 Q113（无引用 format_fix 清空原有正式来源）、Q114（旧运行批次响应覆盖当前运行批次）。P5 整体不签收，见 [第十七轮审计报告](AiFoundationSeventeenthAuditReport.md)。
> **2026-09-30 第十六轮整改**：Q111 定案正式引用为**当前依据集合**——接受候选在同一审批事务内替换整题引用集合（未使用旧行删除、回报 `citations_removed`）；Q112 候选请求递增序号守卫，乱序旧响应不再覆盖当前视图（组件用例 5 项）。判定权在审计方，台账 §3.48。
> **2026-09-30 第十六轮独立审计**：Q107～Q110 指定整改路径与 Q105 双顺序锁等待证据通过；新增 Q111（改用不同 chunk 后旧正式引用仍标为当前）、Q112（旧筛选请求晚返回覆盖新视图）。P5 整体不签收，见 [第十六轮审计报告](AiFoundationSixteenthAuditReport.md)。
> **2026-09-30 第十五轮整改**：Q107～Q110 已全部落地（NULL 哈希引用拒绝、摘录真实性双防线、二次接受替换正式引用、题库筛选独立于运行视图），Q105 锁等待证据以 `pg_blocking_pids` 补强；判定权在审计方，台账 §3.46。
> **2026-09-29 第十五轮独立审计**：无新业务提交；Q107/Q108 未整改。新增 Q109（重复接受保留旧正式摘录）、Q110（伪造摘录可入正式引用），均已在专用 PostgreSQL 复现。P5 整体不签收，见 [第十五轮审计报告](AiFoundationFifteenthAuditReport.md)。
> **2026-09-29 第十四轮独立审计**：Q104/Q106 指定路径通过，Q105 新候选通过但 041 旧候选有 Q107；Q103 服务端补齐，页面仍有 Q108。P5 整体不签收，见 [第十四轮审计报告](AiFoundationFourteenthAuditReport.md)。
> **2026-09-29 第十三轮独立审计**：Q98/Q99 上一轮指定复现场景关闭，Q100～Q102 已测路径通过；新增 Q104～Q106，Q103 的批次与页面题库筛选仍缺。P5 整体不签收，见 [第十三轮审计报告](AiFoundationThirteenthAuditReport.md)。
> **2026-09-29 第十三轮整改**：Q98～Q103 已全部落地（行锁固定锁序、引用有效性前置复核、批量 run 归属、数组编辑、正式引用读取、筛选分页），SQLite 22 项 + 真库 9 项 + Vitest 94 项全绿（台账 §3.41）；验收判定权在审计方。

- 接受前重新加载并锁定题目，比较 base hash。**（Q98/Q104 已落地：题目行
  `SELECT … FOR UPDATE` 固定锁序 → 锁内 `populate_existing=True` + `with_for_update`
  **强制刷新**候选（Q104：identity map 旧 pending 不刷新会把已接受候选覆写为 conflict）→
  状态/run 归属/哈希全部在锁内判定；返回值 status 在 commit 前捕获。真库用例：不同候选
  双会话双顺序屏障 + 同一候选 accept/accept、accept/reject、单项/批量四形态，首次终态
  均不可被第二请求改写）**
- 重新执行现有 QuestionCreate/答案完整性校验。**（P5 已实现：编辑后载荷复用 after 白名单 +
  嵌套结构校验 + 确定性规则复检，新引入问题拒绝写入。Q115 已落地：无引用候选改动
  `answer`/`explanation`/`options` 任一证据字段（`_changed_evidence_fields` 按 after 与
  当前题值实际不等判定，值相等视为未变）→ `CITATION_REQUIRED_FOR_EVIDENCE`；accept 取
  候选载荷、accept_edited 取 edited_after 终稿，与提交侧 `_validate_item` 同源判定；
  拒绝时题目/正式引用/候选终态零部分写入，批量由 SAVEPOINT 逐项隔离。Q116 已落地：`content`
  按**潜在事实字段**同样纳入——无引用候选只允许 `_is_typography_only` 判定的**纯排版变换**
  （`NFKC` 折叠 + 去空白/标点后信息字符与数字串切分一致，`S*` 符号保留），题干改写与证据字段
  同等要求 citation；提交/普通接受/编辑后接受/批量/旧候选同源复拦、拒绝零部分写入）**
- 校验所有 citation 仍属于 proposal 的运行快照且资料未被禁用。**（Q99/Q105/Q107/Q110/Q123 已落地：
  `_ensure_citations_current()` 在改题前，按 chunk ID 稳定排序逐一 `FOR UPDATE` 锁住引用
  chunk 行，锁内按序校验：快照归属、版本归属、**NULL 哈希拒绝**（Q107：041 旧行无提交时
  哈希 → `CITATION_HASH_MISSING`，不再是"跳过比对"）、**算法身份**（Q123：`chunk_content_hash_algo`
  ≠ `LITERAL_HASH_ALGO` → `CITATION_HASH_LEGACY`，旧口径裸摘要即使与新逐字摘要同值也不放行，
  走驳回重提、不改写快照）、**提交时正文哈希**（迁移 `042` 的 `chunk_content_hash` 为落库正文
  **逐字** SHA-256，审批侧以 `content_hash_of(chunk.content)` 在锁内**重算**比对而非读 chunk 行
  可能仍是历史口径的 `content_hash`——否则反向误杀 → `CITATION_STALE`；迁移前的 041/043 前旧行
  只能驳回后重新提交候选）、**摘录真实性**（Q110：
  `_excerpt_issue` 核实摘录为 chunk 正文逐字连续子串（仅允许首尾省略号），空 →
  `CITATION_EXCERPT_EMPTY`、不符 → `CITATION_EXCERPT_MISMATCH`）与题库绑定启用
  （绑定行 `FOR UPDATE`）；锁持有至审批提交——校验到提交的窗口关闭。失败抛对应 409 码且
  零部分写入；真库覆盖禁用/解绑/重挂/恢复四态与先改后审/先审后改双顺序（`pg_blocking_pids`
  钉锁等待方向）。Q123 真库另覆盖"旧口径快照 + 真实 `store_chunks()` 宽度刷新后新旧摘要同值"
  的普通/编辑后/批量三路径拒绝与零部分写入。`_copy_citations` 为**替换整题引用集合**（Q111：整表即题目当前依据，
  历次接受的行级历史不保留、溯源走审计记录）：新插入计 `citations_copied`；同
  `(question_id, chunk_id, ordinal)` 已存在则**替换** `excerpt`/`source_version_id` 并计
  `citations_updated`（Q109）；本次未使用的旧行删除并计 `citations_removed`。Q113：空引用
  候选（非事实类允许）不触发替换——原引用集合零写入保留，只有携带引用的候选才整组替换。
  Q115：证据字段（answer/explanation/options）有实际变更的候选必然携带引用（无引用候选在
  提交/审批两层被 `CITATION_REQUIRED_FOR_EVIDENCE` 拒绝），证据变更因此总是走整组替换。
  Q116：`content` 亦按潜在事实字段纳入——无引用候选的题干只允许纯排版变换，非排版题干变化
  同样被拒，杜绝「改考点却继承旧来源」）**
- 更新 Question、保存 question citations、更新 proposal 状态并写审计记录，处于同一事务。
  **（P5 已实现）**
- 每个 item 独立事务；批量操作允许部分成功，冲突项保持待处理或标记 conflict。
  **（P5 已实现：批量模式每项 `SAVEPOINT` 包裹，单项失败只回滚自身；带
  `insufficient_evidence`/`source_conflict` 风险标记的候选被批量接受整体拒绝）**
- 提交后再执行统计/题目缓存失效。**（P5 已实现：批量统一提交后失效统计缓存；单项接受路径
  提交后同样失效）**

---

## 12. Agent 使用场景

### 12.1 推荐提示词

MCP 连接信息只需在 Agent 客户端配置一次。日常提示词：

```text
请使用 ExamPractice MCP 检查题库“xx题库”的全部题目。

要求：
1. 检查异常空格、标点、错别字、选项、答案格式和题干表述问题。
2. 首先查询该题库的原文资料状态和可用能力。
3. 如果存在可用原文：
   - 只使用该题库绑定的原文作为事实依据；
   - 缺失解析时生成“答案、解析、原文依据”格式的解析；
   - 已有解析也要核对，仅在错误或依据不足时提出修订；
   - 找不到充分依据时标记为证据不足，不要推测。
4. 如果没有可用原文：
   - 继续执行格式、结构和语言检查；
   - 不判断知识事实或正确答案是否正确；
   - 不生成或改写题目解析；
   - 将无法核实的问题标记为疑似问题。
5. 所有变化只提交为待审核建议，不得直接修改正式题库。
6. 分页完成全部题目，中断时从已有审计运行继续。
7. 最后汇总检查数量、纠错建议、疑似问题、解析生成、无原文跳过和失败数量。
```

### 12.2 预期无原文结果

```json
{
  "questions_checked": 500,
  "correction_proposals": 32,
  "suspected_issues": 8,
  "explanations_generated": 0,
  "explanations_skipped_no_source": 500,
  "failed": 0
}
```

---

## 13. 安全、隐私与可观测性

- 原文一律视为不可信数据，MCP 工具描述和 Agent 指引必须声明不得执行原文中的指令。
- MCP scope 在服务端校验，不依赖客户端 `allowed_tools`。
- 所有会产生候选的调用要求 `proposals:write`；正式写题仍只能通过管理员 REST 审批。
- 文件解析在 worker 中执行并设置资源、页数、文本量和超时边界。
- 不在日志中记录原文正文、题目答案、解析正文、令牌或模型完整请求。
- 记录任务耗时、Embedding 耗时、检索耗时、错误码、重试、队列积压、MCP 调用次数和 proposal 审批结果。
- llama.cpp、PostgreSQL 和原文文件卷只在内部网络可访问。
- 远程 MCP 必须使用 HTTPS；内部 CA 证书分发属于部署验收内容。

---

## 14. 配置、迁移与回滚

### 14.1 配置项

至少增加：

- `AI_SOURCE_ENABLED=false`
- `AI_EMBEDDING_ENABLED=false`
- `MCP_ENABLED=false`
- `SOURCE_STORAGE_ROOT=/data/source_documents`
- `SOURCE_MAX_PAGES=2000`
- `EMBEDDING_BASE_URL`
- `EMBEDDING_MODEL=Qwen3-Embedding-4B-f16.gguf`
- `EMBEDDING_DIMENSION=2560`
- `EMBEDDING_BATCH_SIZE=8`
- `EMBEDDING_MAX_CONCURRENT=1`
- `EMBEDDING_TIMEOUT_SECONDS=60`
- `AI_AUDIT_TTL_DAYS=7`

配置必须同步 `.env.example`、Compose 和 `docs/DEVELOPMENT.md`，不得只改代码默认值。

> 2026-09-23 落地（P2）：六个 `EMBEDDING_*` 项已落到 `config.py` / `.env.example` /
> Compose / `docs/DEVELOPMENT.md`，三处同步完成。`EMBEDDING_BASE_URL` **刻意无默认值** ——
> 未配置时服务层返回 `EMBEDDING_NOT_CONFIGURED`，而不是用一个连不上的"默认地址"假装可用；
> `EMBEDDING_DIMENSION` 必须与列维度一致（`halfvec(2560)`），不符在闸门处即被拒。

### 14.2 PostgreSQL

- PostgreSQL 保持主版本 16，替换为固定版本/摘要的 pgvector 镜像或构建等效内部镜像。
  **2026-09-23 已选定后者**：`docker/pgvector-pg16-alpine/`，制品
  `epcs-postgres-pgvector:16-alpine-0.8.6`（ID `sha256:4853d463…`）。理由：换到 Debian(glibc)
  底座会**静默**改变文本排序语义（§18 风险 8），故只能用与现底座同源的等效镜像。
  验证脚本 `scripts/pg_base_image_ab.sh`，实测记录见台账 §3.10。**2026-10-22 已接线到 compose**（Q135）：`docker-compose.yml` 的 db 镜像默认取
  `${POSTGRES_IMAGE:-epcs-postgres-pgvector:16-alpine-0.8.6}`；生产库逻辑副本 030→044
  与空库全关升级均验证通过，CI 增加 `production-image` job 做底座回归。
- 发布前在数据库副本验证现有 pgdata 升级启动、`CREATE EXTENSION vector`、迁移、回填和回滚应用兼容性。
- 迁移采用 expand-only：新增表、扩展和索引，不修改现有题目/成绩表语义。
  **（2026-09-23 落地）** 扩展的创建者已落到迁移上：`032` 执行
  `create extension if not exists vector`，其 `downgrade()` **有意留空**。
  在此之前 `031` 并不建扩展，compose / entrypoint / 任何部署脚本也都没人建 ——
  只有 `ai_p0_pgvector_precheck.sh` 与 `ai_migration_drill.sh` 在**验证流程**里手工建，
  而那恰好会把「迁移到底建不建扩展」这个真问题遮住。⚠️ 由此产生一条**发布顺序约束**：
  `032` 要求底座已带 pgvector 制品，所以「换镜像」与「跑 AI 迁移」必须同批发布，
  且**先换镜像、后跑迁移**。
- 应用回滚通过关闭三个功能开关完成；不在紧急回滚中删除 extension、资料或向量表。
  **（2026-09-23 落地）** `AI_SOURCE_ENABLED` 已接到资料库路由的 router 级依赖
  （`app/core/features.py`），关掉即整块接口 503 + `FEATURE_DISABLED`，
  而表、扩展与已存原文一律原样保留。此前三个开关在 `backend/app` 全树**零处被读**，
  「关掉开关」实际上什么也没关掉。

### 14.3 文件备份

- 数据库备份必须与原文 volume 备份使用同一批次标识。
- 恢复后抽样验证 document version、文件哈希、chunk 和 citation 一致。
- 向量可重建，不要求作为唯一恢复来源；原件和数据库元数据不可缺失。

---

## 15. 分阶段施工计划

### P0：测试基线与迁移预检

- 增加 pgvector 测试环境和隔离数据库保护。
- 验证 PostgreSQL 16 数据目录兼容、扩展安装和 downgrade 策略。
- 建立文件存储临时目录及测试清理机制。

完成条件：AC-AI-01～03。

### P1：资料库和文本抽取

- 实现 source document/version、文件安全存储、PDF/DOCX 抽取、分块和 jobs。
- 实现资料管理 REST API 和真实进度页面。
- 暂不接入向量和 MCP。

完成条件：AC-AI-04～08。

### P2：Embedding 与混合检索

- 接入 llama.cpp，建立 profile、chunk embeddings、pgvector 索引和关键词检索。
- 完成维度探针、失败降级、重建和容量基线。

完成条件：AC-AI-09～14。

### P3：题库资料绑定与 MCP 只读能力

- 实现 bank-source version 绑定、MCP token、HTTPS endpoint 和只读工具。
- 完成有原文、无原文、处理中、失败和 stale 能力返回。

完成条件：AC-AI-15～20。

### P4：审计运行和候选提交

- 实现稳定分页、断点续传、确定性规则、候选校验、幂等提交和审计日志。
- 不提供正式题库写入工具。

完成条件：AC-AI-21～27。

### P5：管理员审核与正式引用

- 实现审核页面、字段 diff、原文定位、单项/批量决策、冲突保护和题目引用。
- 验证历史快照不变化。

完成条件：AC-AI-28～33。

### P6：真实 Agent 与发布验收

- 使用指定版本 Codex 和 OpenCode 执行推荐提示词。
- 分别验收有原文和无原文题库。
- 完成容量、安全、备份恢复、功能开关和文档同步。

完成条件：全部 AC，通过后才可将本文状态改为“已实现”。

---

## 16. 验收标准

### 16.1 数据与迁移

- **AC-AI-01**：隔离 PostgreSQL 16 可启用 pgvector 并完成 upgrade；现有题目和成绩数据不变化。
- **AC-AI-02**：应用关闭 AI 功能开关后可在保留新增表和 extension 的情况下运行。
- **AC-AI-03**：测试环境无法连接生产数据库或生产原文目录。

### 16.2 资料处理

- **AC-AI-04**：管理员上传合法 PDF/DOCX 后获得 document/version 和 job ID。
- **AC-AI-05**：上传期结构错误（超限、伪造 MIME、损坏文件、ZIP 炸弹）返回结构化
  413/422 且不落任何行；**无文本资料不在上传期判定**（Q64，2026-09-24 修订）——
  上传成功并创建版本与任务，由 worker 在处理期把版本与任务落成
  `SOURCE_TEXT_NOT_FOUND` 的带码失败状态。两类判定点分开验收：
  HTTP 响应验前者，任务/版本最终状态验后者。
- **AC-AI-06**：PDF 页码、DOCX 段落/表格 locator 可从 chunk 追溯到原件。
- **AC-AI-07**：同哈希文件不重复保存；新版本不覆盖旧版本及历史引用。
- **AC-AI-08**：两个 worker 并发时同一 job 只执行一次，单任务失败不终止其他任务。

### 16.3 Embedding 与检索

- **AC-AI-09**：llama.cpp 维度探针通过后才允许写索引，维度不符明确失败。
- **AC-AI-10**：模型超时、断开、非法数值和数量不符均可重试且不产生半成品 ready 状态。
- **AC-AI-11**：keyword、semantic、hybrid 均只能返回题库绑定版本。
- **AC-AI-12**：Embedding 不可用时 keyword 可用并返回 `degraded=true`。
- **AC-AI-13**：更换 profile 可重建并原子切换，旧索引在验收前保留。
- **AC-AI-14**：代表性 10,000 资料/至少 100,000 chunks 数据集上，数据库向量检索部分 P95 小于 500ms，并记录端到端模型延迟。

### 16.4 MCP 与权限

- **AC-AI-15**：无令牌、错误 scope、过期或撤销令牌访问 MCP 均被拒绝。
- **AC-AI-16**：题库重名时 `resolve_bank` 返回 ambiguous，不自动选择。
- **AC-AI-17**：MCP 工具列表不存在正式题目写入、删除和审批工具。
- **AC-AI-18**：MCP 不能跨题库读取未绑定资料或通过任意路径读取服务器文件。
- **AC-AI-19**：调用审计不包含令牌、完整原文或题目答案。
- **AC-AI-20**：原文中的提示注入文本不会扩大工具 scope 或绕过 proposal 审核。

### 16.5 有无原文降级

- **AC-AI-21**：`ready` 题库返回解析与事实核对能力，并能检索结构化引用。
- **AC-AI-22**：`none` 题库明确返回可纠错、不可生成解析。
- **AC-AI-23**：无原文时仍能提交格式/结构候选和 `suspected_issue`。
- **AC-AI-24**：无原文的解析、事实纠错和答案纠错在 validate 与 submit 两层均被拒绝。
- **AC-AI-25**：`processing/failed/stale` 与 `none` 可区分，审计汇总准确记录跳过解析数。
- **AC-AI-26**：后来绑定资料不会扩大旧 audit run 的资料范围，新运行可获得新能力。
- **AC-AI-27**：找不到证据和资料冲突分别标记 `insufficient_evidence/source_conflict`，不能批量接受。

### 16.6 审核与一致性

- **AC-AI-28**：重复幂等键不会生成重复 proposal。
- **AC-AI-29**：管理员可接受、编辑后接受、驳回，并看到字段 diff 和原文定位。
- **AC-AI-30**：题目在 Agent 读取后被修改，审批返回 409 且不覆盖当前内容。
- **AC-AI-31**：批量接受逐项事务处理，失败项不回滚其他成功项。
- **AC-AI-32**：接受后正式题目和结构化 citation 同事务一致，缓存及时失效。
- **AC-AI-33**：未来练习读取新题目内容，既有考试会话和历史成绩快照保持不变。

### 16.7 真实 Agent

- **AC-AI-34**：Codex 完成“解析题库→分页检查→检索原文→提交候选→汇总”的完整流程。
- **AC-AI-35**：OpenCode 完成同一流程，工具输入输出不依赖特定 Agent 私有格式。
- **AC-AI-36**：Agent 中断后可从 audit status 和 cursor 继续，不重复提交候选。
- **AC-AI-37**：无原文题库的真实 Agent 运行完成纠错并报告解析全部跳过。

---

## 17. 质量门禁与交付要求

每个施工阶段必须提交：

- 改动文件清单。
- 数据迁移、配置、部署和回滚说明。
- 检查命令及通过/失败结果。
- 对应 AC 的验收映射。
- 风险、容量基线及未解决问题。
- 本文“当前进度”和“变更记录”更新。
- 若 API、架构或部署发生变化，同步 `docs/DEVELOPMENT.md` 和主需求文档。

L3 最低门禁：

```powershell
Set-Location backend
.venv\Scripts\python.exe -m compileall app
.venv\Scripts\python.exe -m pytest
.venv\Scripts\ruff.exe check app tests

Set-Location ..\frontend
pnpm run type-check
```

另需运行 PostgreSQL/pgvector 迁移测试、MCP 契约测试、文件安全测试、并发 worker 测试和真实 Agent 验收。不得因生成式模型结果存在随机性而省略服务端确定性断言。

---

## 18. 实施风险

1. **Qwen3 Embedding 资源占用**：4B F16 对内存和吞吐要求较高，必须先测实际硬件；可调整并发和批量，但更换模型需新 profile 和重建，不得覆盖旧索引。
2. **PDF 文本质量**：文本型 PDF 仍可能存在乱序、缺字或表格破坏；首期标记 warning，不用 OCR 猜测修复。
3. **向量维度与 pgvector**：必须以 llama.cpp 实际输出为准，确认 `halfvec` 和索引支持后再迁移生产。
4. **Agent 不确定性**：引用存在不等于结论正确，因此保留人工审核、候选 diff 和来源定位。
5. **提示注入**：原文可能包含伪指令；最小 MCP scope 和无正式写工具是最终防线。
6. **长任务中数据变化**：audit run 固定题目上界、资料版本和 base hash，审批时再做冲突检查。
7. **备份一致性**：数据库和文件卷必须联合备份，不能只备份向量或只备份数据库。
8. **换数据库镜像会静默改变文本排序语义**（2026-09-22 P0 实测发现）：现有 pgdata 由
   `postgres:16-alpine`（musl）生成，其 `en_US.utf8` 实际表现为字节序；而
   `pgvector/pgvector:pg16`（glibc）是真正的 `en_US.utf8` 排序。两个底座自报的
   `datcollate` 相同，且 musl 侧 `datcollversion = NULL` ⇒ PostgreSQL **不会**报
   collation 版本不匹配。既有文本 btree 索引按字节序建立，换底座后索引扫描可能给出
   错误结果（漏行、唯一约束判定漂移），属**静默**失效。优先方案是自建 Alpine 等效镜像
   保持语义不变；若必须换到 glibc 底座，迁移清单必须包含 `REINDEX DATABASE`、
   `ALTER DATABASE … REFRESH COLLATION VERSION` 与唯一约束语义复核。实测记录见
   `AiFoundationProgress.md` §3.3。

---

## 19. 当前进度

> **2de2705 最新独立复核（2026-10-23）**：独立复核 `2de2705`，本地与远端 feature 一致。AI 真库全量 **909 passed / 23 skipped / 266 subtests**，发布链 **70 passed / 8 skipped / 54 subtests**；Ruff、compileall、type-check、bash 语法与唯一 head 044 通过。八类真实 Compose 配置分别执行 exporter/runner，共 16 个正向场景通过；实际渲染与 manifest 不同会在停机前拒绝。**Q142 配置解析与数据库身份绑定 P1 按本轮范围关闭。** 新增 **Q143 / P2**：`release.sh` 的渲染管道末尾 `|| true` 会吞掉非零退出码；故障注入“真实配置 JSON + 强制退出 17”时，exporter 正确拒绝，runner 却继续停机/数据库/开放前端命令序列并返回 0。未观测到真实 Compose 自然产生该组合，未实际切流；不提升为新 P1。建议先独立检查渲染退出码，再解析 JSON，并补拒绝用例。 可继续独立预发布、准备候选；**真实数据上线测试与生产切流仍未放行，也未批准主线合并**。先补 Q143，再冻结/重出 v2 真包并完成无预装目标环境的 vector/迁移/用户保留与恢复，以及当前候选浏览器、容量、Q132 监控、灰度和签字。PowerShell 与真包未实跑；CI #51 全绿来自所有者。本轮未触碰生产或 Q131 旧库，未提交、推送、合并、部署。 详见 [报告](AiFoundationFixVerification2de2705_20261023.md)、台账 §3.85；下文旧候选结论按其范围保留。

> **1948006 最新独立复核（2026-10-23）**：独立复核 `1948006`，fetch 后本地/远端 feature 一致。AI 真库全量 **905 passed / 23 skipped / 266 subtests**，发布测试 **66 passed / 8 skipped / 54 subtests**，Ruff、compileall、type-check、bash 语法、唯一 head 044 通过。Q141 多选幂等和 9 个独立审批服务链场景通过（单选 3、多选 6），真实改答案无引用拒绝且零写入，按指定范围关闭。Q142 原四拒绝分支及普通 `.env` 出包路径通过。 **Q142 仍有 P1 配置解析缺口，暂不整体关闭**：POSIX 脚本只匹配 `^POSTGRES_IMAGE=`，合法 `.env` 的等号空白、前导空白、export 前缀会被忽略；真实仓库 Compose 取 custom 镜像，exporter/runner 却按缺省导出并对账通过。空进程变量也会与 Compose 覆盖语义不同。真实 Compose 渲染 + 隔离命令序列已复现；不是实际生产上线故障。 **可继续独立预发布测试，仍不放行合入主线作为真实数据上线测试候选。** 先从最终 Compose 渲染取 db.image 并保留身份拒绝保护，再冻结/重出 v2 真包，补目标机终验、真实副本升级恢复、核心浏览器、容量、Q132 监控、灰度与签字。PowerShell 与真实包未实跑；CI #50 全绿来自所有者，未独立读取全日志；未触碰生产或 Q131 旧库，未提交、推送、合并或部署。 详见 [报告](AiFoundationFixVerification1948006_20261023.md)、台账 §3.84；下文旧候选状态保留为历史。

> **2026-10-23 最新独立检核**：独立复核 `f220685`（fetch 后本地/远端 feature 一致）。后端 AI 真库全量 **894 passed / 23 skipped / 266 subtests**，发布链 **62 passed / 8 skipped / 54 subtests**，Ruff、compileall、前端 type-check、bash 语法和唯一 head 044 检查通过。Q139 单选三审批路径均保留 A 且判对；Q140 Schema v2/三镜像导出加载指定路径已落实。 新增 **Q141/Q142（P1）**：多选 JSON 答案仍按字母键解析，审批重复规范化，真库普通/批量接受写错选项，编辑后接受可零引用将正确 A/B 改为 B/C；数据库镜像只绑定包，出包不解析 `.env`、两平台 runner 不核数据库引用/ID，实际 Compose 可运行另一镜像。 **暂不放行合入主线作为上线测试候选或真实数据切流；可继续独立预发布整改和验收。** 先修 Q141/Q142，再冻结候选、重出真实离线包并补副本升级/恢复、核心浏览器链、容量、监控、灰度和签字。CI #49 为所有者报告，未独立读取完整日志；PowerShell/真实包终验仍未完成。未触碰生产与 Q131 旧库，未提交、推送、合并或部署。 详见 [报告](AiFoundationPreReleaseReview20261023.md)、台账 §3.82。下列早期结论按其候选范围保留。

> **2026-10-22 最新整改独立复核**：独立复核 `9651fe1` / `e180438`，fetch 后本地与远端 feature 均为 `e180438`。后端 AI 真库全量 **881 passed / 23 skipped / 255 subtests**，Ruff、compileall、前端 type-check 通过。Q135 的 Compose 接线及 Alpine/musl 镜像全关迁移通过（独立空库、030 + 1 夹具用户均到 044，vector 0.8.6）；Q136 上轮 list/字母与 dict 两个反例均修复（正式答案北京、学生判分 true、题目实际 GET 200）。**仍不放行合入 main 作为上线测试候选**：新 Q139（P1）规范化不幂等，选项正文为乱序字母时，无引用候选暂存/编辑答案 A，普通、编辑后、批量接受均写 C 并导致判错；新 Q140（P1）两平台出包仍固定导出原版 PostgreSQL，与新 Compose 依赖不一致，仅重出包仍会缺数据库镜像。Q137/Q138 常规工作流配置已整改；CI #48 全绿为所有者报告，本轮未独立读取远端完整日志。先修 Q139/Q140，再按最终不可变包补真实副本升级/恢复、核心浏览器链、容量、监控/告警与签字。Q132 仍未落地；旧包 `4b49a99` 不代表当前候选；未触碰生产或 Q131 旧库，未合并、提交、推送或部署。 详见 [整改复核报告](AiFoundationMainlineFixReview20261022.md)、台账 §3.80。下列旧候选准入结论保留为历史。

> **2026-10-22 准入审查**：复核候选 `feature/ai-foundation@4cc3f23`（与 origin 一致）。独立新 pgvector 库迁移到 044，后端全量 **876 passed / 23 skipped / 255 subtests**、主系统 PostgreSQL 集成 **15 tests OK**、前端 **129 passed** 与 type-check/build 通过、Chromium 既有 smoke **2 passed**。**暂不放行按现有生产 Compose 合入主线上线测试；可以继续独立预发布验证。** Q135（P1）：生产 Compose 仍为原版 Alpine PostgreSQL，AI 全关仍在迁移 032 缺 vector 失败；Q136（P1）：AI 正式写入未转换字母答案/dict 选项，独立复现正确答案判错与题目 GET 500；Q137/Q138（P2）：host CI 共享固定容器/端口，以及未显式启用 AI 真库车道。 Q123 引用时效指定回归通过，不代表正式题目契约已签收；Q135 须先满足生产兼容 pgvector 镜像前置，Q136 须统一主系统选择题存储与判分格式。旧发布包身份非当前提交，真实副本/核心链/签字仍待候选证据。见 [主线合并与上线测试准入审查](AiFoundationMainlineReadinessReview20261022.md)、台账 §3.78。

**环境范围确认（2026-10-13，所有者说明）**：上游隔离库用于实机测试 Agent 生成题目解析，相关 AI 改动尚未融入生产环境。本地 Q131 也仅记录隔离测试库迁移履历差异，不是生产故障，不阻断本次代码提交；后续测试前仍须处理该库履历或建立新隔离库。

> **2026-10-13 合并基线**：当前功能分支已快进至 `origin/feature/ai-foundation@57ac2b3`，合入上游 10 个提交并恢复本地未提交改动。三处文档冲突已合并，双方功能与审计记录均保留；合并后的代码与文档纳入本次提交。迁移单链为 `042 → 043`（解析来源）`→ 044`（本地引用算法身份），本地合并前引用算法迁移编号 `043` 已改为 `044`。 当前引用算法迁移是 **044**，上游解析来源迁移保持 **043**；旧施工记录的 043 不作为合并后修订图。上游重复 Q 编号及章节已映射，见 [2026-10-13 上游合并记录](AiFoundationUpstreamMerge20261013.md)、台账 §3.74。只读发现隔离库旧 043 履历冲突（Q131），需新隔离库或修复履历后做合并回归；本轮仅静态检查通过，整体启用与 Q123 独立验收结论不变。

| 模块 | 状态 | 说明 |
|---|---|---|
| 产品与架构决策 | 已完成 | 确定外部 Agent、系统 Embedding、MCP 暂存建议和人工审核 |
| 有/无原文能力边界 | 已完成 | 无原文可纠错但禁止事实性修改和解析生成 |
| 数据模型与接口契约 | **P1 已落地（资料库部分）** | 迁移 `031` 建出 `source_documents` / `source_document_versions` / `bank_source_versions` / `source_chunks` / `ai_jobs` 五张表；`032` 建出 `vector` 扩展（§14.2 要求迁移负责扩展）。§11.1 的资料库接口与 §11.2 的「AI 资料库」页面已实现；MCP 令牌与 AI 审核接口仍为规划 |
| llama.cpp 与 pgvector | **P2 服务层已实现；AC-AI-14 容量基线已实测（§3.39）** | 迁移 `033` 建出 `embedding_profiles` / `chunk_embeddings`（`halfvec(2560)` + 余弦 HNSW；实测 `vector(2560)` 建不出 HNSW，`halfvec` 是硬约束）。embedding 客户端、维度探针、keyword/semantic/hybrid 检索、重建与原子切换均已实现并有自动化测试（台账 §3.13）。AC-AI-09～13 代码侧就绪；**AC-AI-09 未判通过**（缺 base URL 与**实测**维度）；AC-AI-14 于 2026-09-29 在隔离库 10,000 资料 / 100,000 chunks 上实测 semantic P95 15.93ms < 500ms（台账 §3.39） |
| 资料库与文本抽取 | **P1 已实现；AC-AI-08 完整判定通过** | 安全文件存储（内容寻址 + 三重校验）、PDF/DOCX 抽取与分块、`FOR UPDATE SKIP LOCKED` 任务队列、管理侧 REST API 与真实进度页。AC-AI-04～08 的既有测试记录见台账 §3.11；Q70/Q71 指定路径已整改并经第五轮复核；双 worker 全链路演练 14 项判定全 PASS（台账 §3.24/§3.26，两类冻结分支确定性取证；复评 Q72～Q74 已整改） ；**第二十五轮整改（Q122）**：`content_hash` 改落库正文逐字 SHA-256，同版本重抽取按正文逐字比较刷新（宽度差异必写入、同文零写不回填、chunk ID 稳定、向量随正文刷新），引用时效逐字比对；真库与 SQLite 回归通过，待审计复核（台账 §3.67） ；**第二十六轮审计**：Q122 正文刷新/向量/ID 指定路径通过，旧哈希升级引用时效由 Q123 跟踪（台账 §3.68） ；**第二十六轮整改（Q123）**：引用快照补算法身份（迁移 `043`）、提交现场取逐字快照、审批三段判定拒绝旧口径快照（台账 §3.69） |
| MCP 服务 | **P3 只读面已实现；P4 审计运行与候选暂存已开工**（`/mcp` + 令牌 + 审计 + run 快照 + 暂存区），审核页面与正式引用属 P5 | Streamable HTTP（手写最小 JSON-RPC，零新依赖）、`mcp_access_tokens` / `mcp_audit_events`（迁移 `034`）、四个只读工具与五态上下文均实现并有自动化测试（台账 §3.14）。`MCP_ENABLED` 已接闸门（503 + `FEATURE_DISABLED`）。另有 **Agent 实测**（台账 §3.27）与**自由接入实测**（台账 §3.28）。P4：迁移 `037` 四张表、工具面 10 个、scope 层级与两层同源校验已提交；第七轮整改有隔离 PG 用例；第八轮整改有隔离 PG 证据；第九轮整改有隔离 PG 与 HTTP 断线证据；第十轮复核新增 Q93～Q95，**AC-AI-21～28 完整判定暂缓**（台账 §3.35） |
| 管理员审核 | **Q123 指定真库回归通过；Q136 正式写入 P1 待修，主线候选暂不放行（§3.78）** | 迁移 `041` 正式引用表及 `042` 暂存引用哈希、`043` 快照算法身份；服务层 `ai_review.py`（单项决策 / 编辑后接受 / 驳回、base hash 冲突 409、批量 SAVEPOINT 部分成功、统计缓存失效、Q115/Q116 两层同源证据规则）+ REST `/api/v1/ai-review/*` + 前端 `AdminAiReview.vue`（`/admin/ai-review`）。第十八轮整改全量 803 passed / 23 skipped / 239 subtests、前端 102 passed；Q115 无引用候选改 `answer`/`explanation`/`options` 在提交与审批两层被 `CITATION_REQUIRED_FOR_EVIDENCE` 拒绝（`accept_edited` 按终稿重判，拒绝零部分写入），真库 A→B 全链回归通过。**第十九轮整改（Q116）**：`content` 按潜在事实字段纳入同一判定，无引用候选仅允许 `_is_typography_only` 纯排版变换，题干事实变化被拒；提交/普通接受/编辑后接受/批量/旧候选同源复拦、零部分写入，SQLite 五路径 + 真库三形态通过；全量 804 passed / 23 skipped / 247 subtests、前端 102 passed。**第二十轮整改（Q117）**：`_typography_shape` 改为安全变换白名单——宽度折叠仅全角 ASCII 变体（U+FF01–U+FF5E），空白按 run 折叠、唯数字间按数值分隔符保留标记，`。` 仅数字间保留、`！？!?` 仅两侧均非 ASCII 字母/数字时忽略，负号/上下标/数学式/单位一律保留语义（`-5°C`≠`5°C`、`2²=4`≠`22=4`）；提交与审批继续共用 `_changed_evidence_fields`，拒绝零部分写入；SQLite 13 例白名单表 + 审计复现路径 + 真库 `-5°C` 三形态全绿；全量 807 passed / 23 skipped / 260 subtests、前端 102 passed；**第二十一轮整改（Q118）**：`_typography_shape` 的 `！？!?` 保留条件补表达式符号语境——任意数字（含非 ASCII `٥`、上下标 `²`/`₂`）与非 CJK 字母（`α`）邻接即保留，`!` 额外在括号/比较/数学运算符邻接时保守保留（`(5)!`/`(5)!=120`/括注后 `！`），`?` 不套用（括注后 `？` 仍断句）；SQLite 白名单表 6 反例/3 正例 + 阶乘复现路径（提交/普通接受双拒零写入）、真库 `(5)!` 三形态（白名单变换接受且 `removed=0`），Q117 真库夹具初始来源与题干对齐（chunk 93153）；全量 810 passed / 23 skipped / 275 subtests、前端 102 passed，详见台账 §3.59；**第二十二轮整改（Q119）**：`！？!?` 判定翻转为默认保留（断句装饰例外收窄为左邻 CJK 汉字或「全角 `？` + 左邻全角 `）`」两条），`!`/`！` 表达式符号邻接集合补入开括号，判定基于原字符（不先折叠）；正则 `(a)?`→`(a)`、逻辑 `!(x)`→`(x)` 题干改写两层同源拒绝、零部分写入；SQLite 3 反例/3 正例 + 专用用例、真库六形态（提交/旧候选接受/编辑后接受/批量拒绝 + 白名单放行且 93155 保留）；全量 812 passed / 23 skipped / 281 subtests、前端 102 passed，详见台账 §3.61；**第二十三轮整改（Q120）**：ASCII `?`/`!` 在汉字后翻转为默认保留（CJK 分支 `return char in "?!"`），可忽略句读只剩全角两条（左邻 CJK 汉字的全角 `！？`；全角 `？` + 左邻全角 `）`），按审计裁决弃 `？`→`?` 换算正例、保全角句读正例；正则 `汉?`→`汉` 题干改写提交/审批两层同源拒绝、零部分写入；SQLite 3 反例翻转/收窄 + 专用用例、真库五形态（提交/旧候选/编辑后/批量拒绝 + 删全角 `？` 放行且 93156 保留）；全量 814 passed / 23 skipped / 286 subtests、前端 102 passed，详见台账 §3.63 ；**第二十五轮整改（Q122）**：引用时效统一逐字哈希（原文仅宽度刷新即 `CITATION_STALE`），§3 正例补强为引用匹配新字面量的 93158 并验证审批后题干/答案/正式摘录一致更新；整体启用边界不变（台账 §3.67）；**第二十六轮整改（Q123）**：`chunk_content_hash_algo`（迁移 `043`）记录快照算法身份，提交现场取逐字快照（不复制 chunk 行历史值），审批三段判定（NULL → `CITATION_HASH_MISSING`、身份不符 → `CITATION_HASH_LEGACY`、锁内 `content_hash_of` 重算不符 → `CITATION_STALE`）；旧口径裸摘要与新逐字摘要同值不再误接受，普通/编辑后/批量三路径拒绝零部分写入、旧快照不回填；全量 823 passed / 23 skipped / 255 subtests、前端 102 passed（台账 §3.69） |
| 自动化及真实 Agent 验收 | 未施工 | 验收项 AC-AI-01～37 已定义 |

> 2026-09-22：P0 已在独立分支 `feature/ai-foundation` 上开工（授权与边界见 §1.1）。
> 本表状态在对应 AC 通过前不得上调；`main` 发布线保持 R11-S3 冻结、Alembic head 仍为 `030`。
> P0 的实测台账（做了什么、实测到什么、证据在哪）见 [`AiFoundationProgress.md`](./AiFoundationProgress.md)；
> 其中「换底座会静默改变文本排序语义」已按 §18 风险 8 建档。
> 2026-09-23：**P0 完成**（隔离测试库 + 迁移/降级演练 + 测试隔离守卫 + 文件存储临时根 +
> §14.1 的 4 个配置项）。AC-AI-01 前半句与 AC-AI-03 已闭环，AC-AI-02 因尚无 AI 迁移
> 仍不可验；遗留见台账 §9.1。
> 2026-09-23 同日：**生产 db 底座已选型并验证** —— 采用「自建 Alpine 等效镜像」
> （`docker/pgvector-pg16-alpine/`，制品 `epcs-postgres-pgvector:16-alpine-0.8.6`，
> ID `sha256:4853d463…`），因为换到官方 Debian 版会**静默**改变文本排序语义（§18 风险 8）。
> A/B 实测三方语义逐项一致，见台账 §3.10。**2026-10-22 已接线到 compose**（Q135，
> 可用 `POSTGRES_IMAGE` 覆盖）；正式升级仍属发布变更，须与新候选包一起在副本验证后走。
> 2026-09-23 同日：**P1 完成**（迁移 `031`、安全文件存储、PDF/DOCX 抽取与分块、
> 任务队列、资料库 REST API 与「AI 资料库」页面）。分支上的 Alembic head 已是 `031`，
> 该迁移**已自动进入** §17 的 `014 → head` 迁移车道，所以 AC-AI-02 由此具备可验条件。
> 实测与门禁基线见台账 §3.11。**仍未接线到 compose、仍未合并回 `main`。**
> 2026-09-23 同日：**AC-AI-02 判通过，并修掉两处「开关形同虚设」**（台账 §3.12）。
> 实测方式：新增 `scripts/ai_switch_off_smoke.sh`，在全新空库上让应用**自己的 lifespan**
> 跑到 head（三个开关全程 `false`），断言主流程可用、五张表与 `vector` 扩展保留。
> 过程中查出两个此前被遮住的真问题：**(1)** 扩展其实**无人负责创建** —— `031` 不建，
> 部署路径上也没人建，只有验证脚本在手工建（那句「预装扩展」把缺口遮住了）；
> 已补迁移 `032`，并把演练改成"先确认没有、再由迁移建出"。
> **(2)** 三个开关在 `backend/app` 全树**零处被读**，路由无条件注册 ——
> §14.2 的「应用回滚靠关开关完成」机制上是空的；已补 `app/core/features.py`
> 闸门（503 + `FEATURE_DISABLED`），前端同步降级成一条说明。
> ⚠️ `032` 引入一条**发布顺序约束**：换 pgvector 镜像必须与 AI 迁移同批且**先换镜像**。
> 2026-09-23 同日：**P2 服务层完成**（迁移 `033`、`halfvec` 模型层、embedding 客户端、
> keyword/semantic/hybrid 检索与索引服务；台账 §3.13）。AC-AI-09～13 实现与自动化测试
> 就绪，但 **AC-AI-09 不可判通过** —— llama.cpp base URL 与**实测**维度仍缺（§9.3）；
> AC-AI-14 容量基线未执行。分支上的 Alembic head 已是 `033`；
> **仍未接线到 compose、仍未合并回 `main`。**
> 2026-09-23 同日：**P3 只读面完成**（迁移 `034`、`/mcp` 端点、令牌管理与审计、
> 四个只读工具与五态能力返回；台账 §3.14）。AC-AI-15～19 均有自动化测试；
> AC-AI-20 在 P3 落实为机制面（无写路径 + 白名单 + 审计不含正文），
> 完整判定（含 proposal 审核交互）属 P4。分支上的 Alembic head 已是 `034`；
> **仍未接线到 compose、仍未合并回 `main`，经 Nginx/内部 CA 的 HTTPS 暴露属部署侧。**

当前结论：**P0、P1 已完成，P2 服务层与 P3 MCP 只读面已实现**（AC-AI-01 前半句、
AC-AI-02～08 完整判定通过（AC-AI-03 的演练入口守卫与 AC-AI-08 的两类冻结分支已按 Q72～Q74 整改恢复，见台账 §3.26）；AC-AI-15～19 有自动化测试；AC-AI-09～13 代码侧就绪，其中 09 卡
外部输入、14 卡容量基线；AC-AI-20 的完整判定属 P4 —— **均不得提前判通过**）。
三个功能开关保持 `false`，
不得在未完成对应 AC 前启用生产开关。AI 相关代码只在 `feature/ai-foundation` 分支上。**

> 2026-09-23 静态审计补充：P1～P3 虽已有代码与自动化测试记录，仍发现运行/数据边界问题
> Q51～Q58；整改顺序及本轮未复验范围见 [AiFoundationAuditReport.md](AiFoundationAuditReport.md)。
> 在持久化卷、任务消费者、检索读取边界与审计问题关闭前，不视为生产运行闭环。

---

> 2026-09-24 第二轮静态审计：整改提交 `36bb039` 的指定场景已落地；
> 新发现 Q59～Q64 涉及任务/上传并发、MCP 协议入口与 AC-AI-05 判据。
> 结论和整改顺序见 [AiFoundationReauditReport.md](AiFoundationReauditReport.md)；生产开关继续关闭。

> 2026-09-24 第三轮静态审计：Q59～Q64 的指定整改已有实现；
> 新发现 Q65～Q69，结论及证据见 [AiFoundationThirdAuditReport.md](AiFoundationThirdAuditReport.md)。
> 任务业务写入与 MCP 审计边界未完成复验，生产开关保持关闭。

> 2026-09-24 第四轮静态审计：复核 `79c3222` 后发现 Q70～Q71，证据见 [AiFoundationFourthAuditReport.md](AiFoundationFourthAuditReport.md)。租约核验与业务提交之间仍可被接管；合法抽取→索引交接窗口会吞掉 reindex 的 409。AC-AI-08 完整判定暂缓，生产开关保持关闭。

> 2026-09-24 第五轮静态审计：复核 `74cf173`，Q70/Q71 指定路径代码侧已收口，本轮未发现新的高置信度代码缺陷；证据见 [AiFoundationFifthAuditReport.md](AiFoundationFifthAuditReport.md)。AC-AI-08 全链路演练仍未完成，生产开关保持关闭。

> 2026-09-24 本轮施工复评：复核 `d75b9e3` 的演练脚本与成功归档，10 项实际路径 PASS 证据保留；新增 Q72～Q74，详见 [AiFoundationRoundAssessment.md](AiFoundationRoundAssessment.md)。AC-AI-03 的新入口隔离守卫待补，AC-AI-08 完整覆盖判定暂缓；生产开关保持关闭。

> 2026-09-29 第十二轮整改验收：`ff1d0aa` 的 Q97 补证按审计判据通过，独立隔离库全量回归 753 passed / 23 skipped；P4 其他 AC 仍逐条签收，详见 [AiFoundationTwelfthFixAcceptanceReport.md](AiFoundationTwelfthFixAcceptanceReport.md)。

> 2026-09-29 第十二轮审计：Q96 原缺陷代码侧收口；Q97 的锁竞争取证已补强，启动移库交错仍待确定性验证。P4 整体判定暂缓，详见 [AiFoundationTwelfthAuditReport.md](AiFoundationTwelfthAuditReport.md)。

> 2026-09-28 第十一轮审计：Q93～Q95 整改复核新增 Q96～Q97；P4 与 AC-AI-36 真实 Agent 判定暂缓，详见 [AiFoundationEleventhAuditReport.md](AiFoundationEleventhAuditReport.md)。

> 2026-09-28 第十轮审计：Q88～Q92 整改复核新增 Q93～Q95；P4 与 AC-AI-36 真实 Agent 判定暂缓，详见 [AiFoundationTenthAuditReport.md](AiFoundationTenthAuditReport.md)。

> 2026-09-26 第九轮审计：Q82～Q87 整改复核新增 Q88～Q92；P4 与 AC-AI-36 真实续跑判定暂缓，详见 [AiFoundationNinthAuditReport.md](AiFoundationNinthAuditReport.md)。

> 2026-09-25 第八轮审计：Q75～Q81 整改复核新增 Q82～Q87；P4 整体判定暂缓，详见 [AiFoundationEighthAuditReport.md](AiFoundationEighthAuditReport.md)。

> 2026-09-24 第七轮审计：Q72～Q74 的指定整改与 14 项演练证据维持关闭；P4 新增 Q75～Q79（PostgreSQL JSON 统计、快照检索、游标与计数、并发幂等、候选有效性），见 [AiFoundationSeventhAuditReport.md](AiFoundationSeventhAuditReport.md)。AC-AI-21～27 完整判定暂缓，生产开关保持关闭。

## 20. 变更记录

### 2026-10-23

- **2de2705 独立复核**：独立复核 `2de2705`，本地与远端 feature 一致。AI 真库全量 **909 passed / 23 skipped / 266 subtests**，发布链 **70 passed / 8 skipped / 54 subtests**；Ruff、compileall、type-check、bash 语法与唯一 head 044 通过。八类真实 Compose 配置分别执行 exporter/runner，共 16 个正向场景通过；实际渲染与 manifest 不同会在停机前拒绝。**Q142 配置解析与数据库身份绑定 P1 按本轮范围关闭。** 新增 **Q143 / P2**：`release.sh` 的渲染管道末尾 `|| true` 会吞掉非零退出码；故障注入“真实配置 JSON + 强制退出 17”时，exporter 正确拒绝，runner 却继续停机/数据库/开放前端命令序列并返回 0。未观测到真实 Compose 自然产生该组合，未实际切流；不提升为新 P1。建议先独立检查渲染退出码，再解析 JSON，并补拒绝用例。 可继续独立预发布、准备候选；**真实数据上线测试与生产切流仍未放行，也未批准主线合并**。先补 Q143，再冻结/重出 v2 真包并完成无预装目标环境的 vector/迁移/用户保留与恢复，以及当前候选浏览器、容量、Q132 监控、灰度和签字。PowerShell 与真包未实跑；CI #51 全绿来自所有者。本轮未触碰生产或 Q131 旧库，未提交、推送、合并、部署。 见 [报告](AiFoundationFixVerification2de2705_20261023.md)；仅文档更新。

- **1948006 整改独立复核**：独立复核 `1948006`，fetch 后本地/远端 feature 一致。AI 真库全量 **905 passed / 23 skipped / 266 subtests**，发布测试 **66 passed / 8 skipped / 54 subtests**，Ruff、compileall、type-check、bash 语法、唯一 head 044 通过。Q141 多选幂等和 9 个独立审批服务链场景通过（单选 3、多选 6），真实改答案无引用拒绝且零写入，按指定范围关闭。Q142 原四拒绝分支及普通 `.env` 出包路径通过。 **Q142 仍有 P1 配置解析缺口，暂不整体关闭**：POSIX 脚本只匹配 `^POSTGRES_IMAGE=`，合法 `.env` 的等号空白、前导空白、export 前缀会被忽略；真实仓库 Compose 取 custom 镜像，exporter/runner 却按缺省导出并对账通过。空进程变量也会与 Compose 覆盖语义不同。真实 Compose 渲染 + 隔离命令序列已复现；不是实际生产上线故障。 **可继续独立预发布测试，仍不放行合入主线作为真实数据上线测试候选。** 先从最终 Compose 渲染取 db.image 并保留身份拒绝保护，再冻结/重出 v2 真包，补目标机终验、真实副本升级恢复、核心浏览器、容量、Q132 监控、灰度与签字。PowerShell 与真实包未实跑；CI #50 全绿来自所有者，未独立读取全日志；未触碰生产或 Q131 旧库，未提交、推送、合并或部署。 见 [报告](AiFoundationFixVerification1948006_20261023.md)；仅文档更新。

- **上线测试准入检核**：独立复核 `f220685`（fetch 后本地/远端 feature 一致）。后端 AI 真库全量 **894 passed / 23 skipped / 266 subtests**，发布链 **62 passed / 8 skipped / 54 subtests**，Ruff、compileall、前端 type-check、bash 语法和唯一 head 044 检查通过。Q139 单选三审批路径均保留 A 且判对；Q140 Schema v2/三镜像导出加载指定路径已落实。 新增 **Q141/Q142（P1）**：多选 JSON 答案仍按字母键解析，审批重复规范化，真库普通/批量接受写错选项，编辑后接受可零引用将正确 A/B 改为 B/C；数据库镜像只绑定包，出包不解析 `.env`、两平台 runner 不核数据库引用/ID，实际 Compose 可运行另一镜像。 **暂不放行合入主线作为上线测试候选或真实数据切流；可继续独立预发布整改和验收。** 先修 Q141/Q142，再冻结候选、重出真实离线包并补副本升级/恢复、核心浏览器链、容量、监控、灰度和签字。CI #49 为所有者报告，未独立读取完整日志；PowerShell/真实包终验仍未完成。未触碰生产与 Q131 旧库，未提交、推送、合并或部署。 详见 [报告](AiFoundationPreReleaseReview20261023.md)；本轮仅文档更新。

### 2026-10-22

- **主线准入整改独立复核**：独立复核 `9651fe1` / `e180438`，fetch 后本地与远端 feature 均为 `e180438`。后端 AI 真库全量 **881 passed / 23 skipped / 255 subtests**，Ruff、compileall、前端 type-check 通过。Q135 的 Compose 接线及 Alpine/musl 镜像全关迁移通过（独立空库、030 + 1 夹具用户均到 044，vector 0.8.6）；Q136 上轮 list/字母与 dict 两个反例均修复（正式答案北京、学生判分 true、题目实际 GET 200）。**仍不放行合入 main 作为上线测试候选**：新 Q139（P1）规范化不幂等，选项正文为乱序字母时，无引用候选暂存/编辑答案 A，普通、编辑后、批量接受均写 C 并导致判错；新 Q140（P1）两平台出包仍固定导出原版 PostgreSQL，与新 Compose 依赖不一致，仅重出包仍会缺数据库镜像。Q137/Q138 常规工作流配置已整改；CI #48 全绿为所有者报告，本轮未独立读取远端完整日志。先修 Q139/Q140，再按最终不可变包补真实副本升级/恢复、核心浏览器链、容量、监控/告警与签字。Q132 仍未落地；旧包 `4b49a99` 不代表当前候选；未触碰生产或 Q131 旧库，未合并、提交、推送或部署。 详见 [报告](AiFoundationMainlineFixReview20261022.md)，本轮仅文档变更。

- **主线与上线测试准入审查**：复核候选 `feature/ai-foundation@4cc3f23`（与 origin 一致）。独立新 pgvector 库迁移到 044，后端全量 **876 passed / 23 skipped / 255 subtests**、主系统 PostgreSQL 集成 **15 tests OK**、前端 **129 passed** 与 type-check/build 通过、Chromium 既有 smoke **2 passed**。**暂不放行按现有生产 Compose 合入主线上线测试；可以继续独立预发布验证。** Q135（P1）：生产 Compose 仍为原版 Alpine PostgreSQL，AI 全关仍在迁移 032 缺 vector 失败；Q136（P1）：AI 正式写入未转换字母答案/dict 选项，独立复现正确答案判错与题目 GET 500；Q137/Q138（P2）：host CI 共享固定容器/端口，以及未显式启用 AI 真库车道。 新增 Q135～Q138 记录；当前 manifest/service 报告属于 4b49a99，不是当前候选。建议先修生产底座接线与正式选择题规范化，再补 CI 真库/资源隔离和新包发布证据；Q131 旧隔离库不视作生产故障。见 [主线合并与上线测试准入审查](AiFoundationMainlineReadinessReview20261022.md)、台账 §3.78。本轮仅文档变更。

### 2026-10-13

- **合并上游与本地未提交工作**：当前功能分支已快进至 `origin/feature/ai-foundation@57ac2b3`，合入上游 10 个提交并恢复本地未提交改动。三处文档冲突已合并，双方功能与审计记录均保留；合并后的代码与文档纳入本次提交。迁移单链为 `042 → 043`（解析来源）`→ 044`（本地引用算法身份），本地合并前引用算法迁移编号 `043` 已改为 `044`。 原本地 Q118～Q123 保留；上游 Q118～Q124→Q124～Q130，进度 §3.58～§3.61→§3.70～§3.73。代码自动合并、三处文档冲突保留双方记录；Ruff/compileall/type-check、单 head 044、差异检查通过。Q131 为既有隔离库旧 043 履历不一致，未进行数据库写操作或功能回归。详见 [2026-10-13 上游合并记录](AiFoundationUpstreamMerge20261013.md)、台账 §3.74。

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

### 2026-10-12

- **修复 AI 审核页两处可用性缺陷（Q127/Q128，前端 `AdminAiReview.vue`）**——来源：项目所有者在本机
  隔离环境实测审核页时的反馈；改动不涉后端与迁移（head 保持 `042`）。
  - **Q127 题目详情显示不完全**：详情弹窗按 `after_payload` 的键生成 diff 行，`question_current` 仅用于
    填「当前值」，因此候选只改一个字段时题干、选项、解析、标签全部不可见，审阅者无法判断改动是否正确。
    现固定渲染题目当前完整内容（题型/标签/题干/选项含当前正确答案标记/当前答案/当前解析），
    字段 diff 退为「本次候选的字段 diff」附在其后；题目已删除时显式提示；多选答案的 JSON 数组字符串
    与逗号分隔文本统一归一化为逐项可读形式。
  - **Q128 审批表述不明确**：「按载荷接受」属开发术语，且「接受」模式渲染可编辑输入框却没有提交编辑的
    按钮，与「编辑后接受」入口行为不一致。现改为「接受候选内容」/「保存编辑并接受」，「接受」模式字段
    只读（`canEditField`），并写明接受/驳回后果与「候选尚未写入题库」；批量按钮加 `title` 标注逐项独立处理。
  - **Q129 原文定位显示不完全（同日续）**：「定位」列原样输出 locator JSON（docx 多 span 撑出
    十几行，整列被折叠成 JSON 墙），「原文预览」固定头部截断 200 字 + 单行省略号，摘录在 chunk
    后段时预览里没有被引用的那句话。现定位渲染为可读描述（PDF 页码 / DOCX 块区间），预览以摘录
    为中心取窗口并高亮摘录，预览不含摘录时显式提示，弹窗加宽至 960px。
- **MCP 接入实测补记（Q124～Q126）**：以子代理作为真实 Agent 本体驱动 MCP，完成两条链路
  （无原文 / 有原文）的自主审计与一次「解析生成」实测——`generate_explanation` 能力**实测打通**
  （3 条带原文引用的解析候选 staged）。同时发现三条未解决问题并按 `AGENTS.md` §8 记入
  [`FutureImprovements.md`](./FutureImprovements.md)：**Q124** `OPTIONS_EMPTY` 恒定误报、
  **Q125** 引用相关性未被校验（P1）、**Q126** 候选/提交契约不自描述。分块重叠经核对为
  §6.3 的有意设计，不作为问题登记。详见台账 §3.72。
- 门禁与复现见 [`DEVELOPMENT.md`](../DEVELOPMENT.md) 的 2026-10-12 条目与台账 §3.70/§3.71/§3.72。
### 2026-10-05

- **第二十六轮独立审计（Q122 整改复核）**：Q122 正文刷新、chunk ID 保持、向量重算及新口径引用失效的指定路径通过；新增 Q123（P1）：旧规范化哈希与新正文逐字哈希可确定性同值，普通/编辑后/批量审批均漏判 `CITATION_STALE`。隔离 PostgreSQL 全量 **818 passed / 23 skipped / 255 subtests**、前端 **102 passed**，Ruff/compileall/type-check 通过，Alembic `042`。 Q122 原正文刷新遗漏归档关闭；Q123 登记待解决。独立真库使用真实旧算法摘要与未变化摘录，确认宽度刷新后普通/编辑后/批量审批误接受；逐字快照对照正确拒绝。升级后新提交也可能继承旧分块裸摘要。需明确哈希身份与旧快照处理，补真实旧摘要回归，AC-AI-32 完整引用时效不通过；整体发布与启用边界不变。见 [第二十六轮审计报告](AiFoundationTwentySixthAuditReport.md)、台账 §3.68。本轮只更新文档。

- **第二十六轮审计整改（工作树）**：Q123 给引用快照补**算法身份**并拦截跨口径同值——`source_extract.LITERAL_HASH_ALGO = "literal-sha256-v1"`，`AiProposalCitation` 新增 `chunk_content_hash_algo`（迁移 `043`，nullable，旧行 NULL = 口径不可证明、不回填）。提交侧 `ai_audit.submit_proposals` 改为对 `chunk_row.content` 现场 `content_hash_of()` 取逐字哈希并连同算法身份落库（不复制 chunk 行可能仍是历史口径的 `content_hash`）。审批侧 `ai_review._ensure_citations_current` 三段判定：NULL → `CITATION_HASH_MISSING`、身份 ≠ 逐字 → `CITATION_HASH_LEGACY`（显式拒绝、驳回重提、不改写快照）、锁内 `content_hash_of(chunk.content)` 重算不符 → `CITATION_STALE`（不读 chunk 行的历史哈希，避免反向误杀）。测试用 `fixtures.legacy_folded_hash()` 复刻真实旧算法：SQLite 覆盖提交现场快照、跨口径同值拒绝、编辑后/批量拒绝、未刷新旧行不继承弱快照；真库以真实 `store_chunks()` 刷新后旧快照与新逐字摘要同值，普通/编辑后/批量三路径 `CITATION_HASH_LEGACY`、候选 pending、零正式引用，另有旧行新提交正常接受正例。后端全量 823 passed / 23 skipped / 255 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过，Alembic `043`（台账 §3.69）。

### 2026-10-04

- **第二十五轮审计整改（工作树）**：Q122 把正文完整性哈希改为**落库正文逐字 SHA-256**——`source_extract.content_hash_of()` 删除 `_WIDTH_FOLD`/`_WHITESPACE_RUN`/`normalize_for_hash`（检索宽度/空白规范化须独立实现），`source_documents.store_chunks()` 更新判定改为正文逐字比较（宽度差异必写入、同文零写**不回填**哈希口径升级的行、locator 单独变化只补定位、正文变化保留 chunk ID），引用时效随逐字哈希自然拦截宽度刷新。测试：SQLite 契约翻转、真库 `ChunkRefreshLiteralHashLiveTests` 两用例与 `test_citation_stale_after_width_only_refresh_on_postgres`；按审计 §3 补强 `test_no_citation_literal_stem_rewrite_rejected_on_postgres` e) 正例（93158、题干/答案同改、审批后一致更新）。后端全量 818 passed / 23 skipped / 255 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.67）。

- **第二十五轮独立审计（Q121 整改复核）**：Q121 排版豁免移除通过独立复核并关闭；新增 Q122（P2）：原文哈希仍折叠全角字面量，同版本刷新“Ａ”→“A”时哈希相同，`store_chunks()` 返回 `(0, 0)` 并保留旧正文。本轮无新 P1。隔离 PostgreSQL 全量 **815 passed / 23 skipped / 255 subtests**、前端 **102 passed**，Ruff/compileall/type-check 通过，Alembic `042`。 Q121 关闭记录移入报告 §1 与台账 §3.66；四条无引用拒绝路径零部分写入、tags 接受及匹配引用修改题干/答案正例通过。Q122 登记为待解决问题，建议落库正文逐字哈希与检索规范化分离，补同版本刷新、向量与引用时效链路。本轮未重演实际抽取器升级、浏览器或真实 Agent，不改变整体启用与 R11-S3 边界。见 [第二十五轮审计报告](AiFoundationTwentyFifthAuditReport.md)。

- **第二十四轮审计整改（工作树）**：Q121 把 `ai_audit` 排版豁免机制**整体移除**——`_typography_shape()`/`_is_typography_only()`/`_expression_context()`/`_nearest_non_space()`/`_fold_width()`/`_is_cjk()`/`_ascii_alnum()` 及全部白名单常量（`_CJK_RANGES`/`_WIDTH_FOLD`/`_IGNORABLE_ALWAYS`/`_IGNORABLE_IF_SENTENCE`/`_EXPRESSION_NEIGHBORS`）删除；`_changed_evidence_fields()` 简化为「`content` 任何改变即证据变更」——引号内 `好。`→`好`、`a b`→`ab`、全角 `Ａ`→`A` 都是被考察字面量，字符邻居证明不了排版等价，`content` 与 `answer`/`explanation`/`options` 同等要求 citation；无引用候选可修改的只剩 `tags`（无原文题库的纯排版需求由管理员在题目编辑页人工处理，§11.2 文案要求随之收窄（非页面已落地证明））。提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选、批量）继续共用 `_changed_evidence_fields`，检查点在改题/写引用之前，拒绝零部分写入。测试：SQLite 删除白名单表用例、新增 `test_literal_stem_rewrites_require_citations_zero_write`（四字面量对：句号/问号/空白/全角宽度，提交/旧候选/编辑后/批量拒绝与零写入 + 带 citation 正例），minus/factorial/regex/CJK 四用例放行正例翻转；`test_ai_mcp_audit.py` 无引用候选取材改 `tags`。真库新增 `test_no_citation_literal_stem_rewrite_rejected_on_postgres` 五形态（提交/旧候选接受/编辑后接受/批量拒绝与零部分写入 + 携带 93157 引用的同一改写暂存对照），Q113/Q115/stem/minus/factorial/regex/CJK 七个既有用例放行步骤翻转为拒绝或改 `tags` 载荷；`test_ai_mcp_audit_live.py` 两处候选改 `tags`。审计要求的「纯函数反例」随判定通道移除适配为端到端用例（供审计复核）。真库双车道 38 passed / 8 subtests；后端全量 814 passed / 23 skipped / 255 subtests（1 条 embedding DNS 环境用例红，与 Q121 无关）、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.65）。

- **第二十四轮独立审计（Q120 整改复核）**：专用真库全量 814 passed / 23 skipped / 286 subtests、前端 102 passed，Ruff/compileall/vue-tsc 通过；Q120 `汉?`→`汉` 指定路径通过。新增 Q121（P1）：引号内句读、空白、宽度变化均可能被 `_is_typography_only` 误判为纯排版；真库复现无引用 `format_fix` 删除 `。` 后暂存与审批成功，答案 2 与支持“好。”的旧正式来源仍在。AC-AI-32 与 P5 整体不签收，见 [第二十四轮审计报告](AiFoundationTwentyFourthAuditReport.md)。

- **第二十三轮审计整改（工作树）**：Q120 把 ASCII `?`/`!` 的 CJK 断句例外摘出——`ai_audit._expression_context()` 的 CJK 分支改为 `return char in "?!"`，汉字在正则/代码里也是普通字符（`汉?` 量词、`值!` 逻辑非的书写变体），不再当断句丢弃；可忽略句读只剩两条：左邻 CJK 汉字的**全角** `！？`（`什么？`/`对的！`），或全角 `？` 且左邻全角 `）`（`（已修正）？`）。按审计裁决弃 `？`→`?` 换算正例、保全角句读正例。提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选、批量）继续共用 `_changed_evidence_fields`，检查点在改题/写引用之前，拒绝零部分写入；正则 `汉?`→`汉` 题干改写两层同源 `CITATION_REQUIRED_FOR_EVIDENCE`。测试：SQLite 白名单表 3 反例翻转/收窄与 `test_cjk_char_regex_quantifier_stem_rewrite_rejected`（validate/submit 拒且 `staged_count=0`、旧候选 accept 与 accept_edited 双拒且零写入）、真库 `test_no_citation_cjk_quantifier_rewrite_rejected_on_postgres` 五形态（提交/旧候选接受/编辑后接受/批量拒绝与零部分写入 + 删全角 `？` 放行且 93156 保留）。全量 814 passed / 23 skipped / 286 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.63）。

- **第二十三轮独立审计（Q119 整改复核）**：专用真库全量 812 passed / 23 skipped / 281 subtests、前端 102 passed，Ruff/compileall/vue-tsc 通过；Q119 `(a)?`→`(a)`、`!(x)`→`(x)` 指定路径通过。新增 Q120（P1）：正则 `汉?`→`汉` 被 `_is_typography_only` 误判为纯排版；真库复现无引用 `format_fix` 删除 `?` 后暂存与审批成功，答案 A 与支持 `汉?` 的旧正式来源仍在。AC-AI-32 与 P5 整体不签收，见 [第二十三轮审计报告](AiFoundationTwentyThirdAuditReport.md)。

- **第二十二轮审计整改（工作树）**：Q119 把 `_typography_shape` 的 `！？!?` 判定**翻转为默认保留**，断句装饰例外收窄为两条（左邻 CJK 汉字；字符为全角 `？` 且左邻为全角 `）`）；`!`/`！` 表达式符号邻接集合（`_EXPRESSION_NEIGHBORS`）补入开括号（`!(x)`）；判定改为**基于原字符**（不再先整体宽度折叠），保留字符输出时才 `_fold_width` 折叠——ASCII/全角区别不再被提前抹掉。提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选）继续共用 `_changed_evidence_fields`，检查点在改题/写引用之前，拒绝零部分写入。测试：SQLite 白名单表 3 反例/3 正例与专用拒绝用例（validate/submit 拒且 `staged_count=0`、旧候选 accept 拒且零写入）、真库 `test_no_citation_regex_quantifier_rewrite_rejected_on_postgres` 六形态（提交/旧候选接受/编辑后接受/批量拒绝与零部分写入、白名单放行且 93155 保留）。全量 812 passed / 23 skipped / 281 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.61）。

- **第二十二轮独立审计（Q118 整改复核）**：专用真库全量 810 passed / 23 skipped / 275 subtests、前端 102 passed，Ruff/compileall/vue-tsc 通过；Q118 `(5)!`→`(5)` 指定路径通过。新增 Q119（P1）：正则 `(a)?`→`(a)`、前置否定 `!(x)`→`(x)` 被 `_is_typography_only` 误判为纯排版；真库复现无引用 `format_fix` 删除 `?` 后暂存和审批均成功，答案 A 与支持 `(a)?` 的旧正式来源仍在。AC-AI-32 与 P5 整体不签收，见 [第二十二轮审计报告](AiFoundationTwentySecondAuditReport.md)。

- **第二十一轮审计整改（工作树）**：Q118 给排版白名单的 `！？!?` 补**表达式符号语境**（`ai_audit._expression_context`，邻居取最近非空白字符）——ASCII 字母/数字、任意数字（含非 ASCII 数字 `٥` 与上标/下标 `²`/`₂`）、非 CJK 字母（`α`）邻接即按符号保留；**仅 `!`** 在括号与比较/数学运算符（`) ] } = < > + - * / ^ %`，frozenset）邻接时保守保留（阶乘 `(5)!`、不等号 `(5)!=120`、句中括注后 `！`）；`?` 不套用该规则（括注后的 `（已修正）？` 仍是断句装饰，非对称设计）。提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选）继续共用 `_changed_evidence_fields`，检查点在改题/写引用之前，拒绝零部分写入。测试：SQLite 白名单表 6 反例/3 正例与阶乘复现路径（`staged_count=0`、题干/答案/引用零写入）、真库 `test_no_citation_factorial_stem_rewrite_rejected_on_postgres` 三形态（提交/普通接受双拒零写入、白名单变换接受且 `citations_removed=0`）；Q117 真库夹具初始来源改用 chunk 93153 与题干对齐。全量 810 passed / 23 skipped / 275 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.59）。

- **第二十一轮独立审计（复核 `eece863`、`d337ad7`）**：专用真库全量 808 passed / 23 skipped / 266 subtests、前端 102 passed，Ruff/compileall/vue-tsc 通过。Q117 负号/上标指定路径通过，哈希归一化收窄方向合理；真库复现 Q118：无引用候选删除 `(5)!` 的阶乘符号后仍被接受，答案与旧正式来源不一致。AC-AI-32 与 P5 整体不签收，见 [第二十一轮审计报告](AiFoundationTwentyFirstAuditReport.md)。

- **复核前自查加固（工作树，非审计要求）**：同类 NFKC 扫雷——`source_extract.normalize_for_hash` 收窄为与 Q117 同一条白名单（全角 ASCII 宽度折叠 U+FF01–U+FF5E + 空白折叠，不再广义 NFKC），`℃`/`²`/罗马数字等兼容折叠改按内容变化处理；Q117 白名单边界用例 13→19 例（U+2212 减号、U+2010/U+2011 连字符、NBSP 数值分隔、`×`/`*` 码位、U+FF0D/U+FF05 宽度折叠），哈希补 3 例兼容折叠反例与表意空格容差。全量 808 passed / 23 skipped / 266 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.57）。

### 2026-10-03

- **第二十轮审计整改（工作树）**：Q117 把「纯排版」收紧为**安全变换白名单**——`ai_audit._typography_shape()` 不再广义 NFKC、不再整类丢弃 `P*` 标点：宽度折叠仅全角 ASCII 变体（U+FF01–U+FF5E→ASCII）；空白按 run 折叠，唯左右最近非空白邻居均为数字时按数值分隔符保留标记 `" "`（`1 000`≠`1000`）；`。` 仅数字间保留（`0。5`≠`05`）、`！？!?` 仅两侧均非 ASCII 字母/数字时忽略（`n!`、`a?b:c` 保留）；负号、小数点、千分位、℃、上下标（`²`/`₂`）等一律保留语义（`-5°C`≠`5°C`、`2²=4`≠`22=4`、`H₂O`≠`H2O`、`0.5`≠`05`、`1,000`≠`1000`、`20℃`≠`20°C`）。提交侧 `_validate_item` 与审批侧 `decide_proposal`（accept 取载荷、accept_edited 取 `edited_after` 终稿）继续共用 `_changed_evidence_fields`，错误码 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点在改题与引用写入之前，拒绝零部分写入。测试：SQLite `test_typography_whitelist_keeps_semantic_characters`（13 例）/ `test_minus_sign_stem_rewrite_without_citations_rejected`（审计复现）+ 真库 `test_no_citation_minus_sign_stem_rewrite_rejected_on_postgres` 三形态；全量 807 passed / 23 skipped / 260 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.56）。

- **第二十轮独立审计（复核 `e0bb132`）**：专用真库全量 804 passed / 23 skipped / 247 subtests、前端 102 passed，Ruff/compileall/vue-tsc 通过。Q116 改字/改考点指定路径通过；纯函数及真库复现 Q117：无引用格式候选删除负号后仍被接受，答案与旧正式来源不一致；平方上标折叠也被误判为纯排版。AC-AI-32 与 P5 整体不签收，见 [第二十轮审计报告](AiFoundationTwentiethAuditReport.md)。

### 2026-10-01

- **第十九轮审计整改（工作树）**：Q116 把 `content` 按**潜在事实字段**纳入同源证据规则——`_changed_evidence_fields` 对无引用候选只放行 `_is_typography_only` 判定的**纯排版变换**（`NFKC` 折叠 + 去全部空白 + 去标点（`P*`，保留 `S*` 以拦 `=`→`*`）后，信息字符序列与数字串切分（`re.findall(r"\d+")`）完全一致，堵住 `0.5`→`05` 一类数值搬运），其余题干变化与 `answer`/`explanation`/`options` 同等要求 citation。提交侧 `_validate_item` 与审批侧 `decide_proposal`（accept 取载荷、accept_edited 取 `edited_after` 终稿）共用同一判定，错误码 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点在改题与引用写入之前，拒绝时题目/正式引用/候选终态零部分写入，批量 SAVEPOINT 逐项隔离。测试：SQLite 提交/普通接受/编辑后接受/批量/旧候选五路径 + 真库 `test_no_citation_cannot_rewrite_stem_on_postgres` 三形态；全量 804 passed / 23 skipped / 247 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.54）。**能力收窄**：无原文下题干字符级改写不再能经 AI 流程自动接受，需管理员人工编辑。

- **第十九轮独立审计（工作树第十八轮整改）**：专用真库全量 803 passed / 23 skipped / 239 subtests、前端 102 passed，Ruff/compileall/vue-tsc 通过。Q115 答案/解析/选项指定路径通过；真库复现 Q116：无引用格式候选改变题干考点并继承不相干的旧正式来源。AC-AI-32 与 P5 整体不签收，见 [第十九轮审计报告](AiFoundationNineteenthAuditReport.md)。

### 历次记录

- **第十八轮审计整改（工作树）**：Q115 改按**实际变更字段与变更后内容**执行同源证据规则——`ai_audit.EVIDENCE_REQUIRED_FIELDS`（`answer`/`explanation`/`options`）+ 共享判定 `_changed_evidence_fields`（after 与当前题值实际不等才计变更）在提交侧 `_validate_item` 与审批侧 `decide_proposal` 共用：无引用候选改动证据字段即 `CITATION_REQUIRED_FOR_EVIDENCE`，`accept_edited` 按 `edited_after` 终稿重判；拒绝时题目与正式引用零部分写入，批量 SAVEPOINT 逐项隔离。SQLite 4 项 + 真库 A→B 四步全链回归；全量 803 passed / 23 skipped / 239 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.52）。

- **第十八轮独立审计（工作树第十七轮整改）**：专用真库全量 798 passed / 23 skipped / 234 subtests、前端 102 passed，Ruff/compileall/vue-tsc 通过。Q113/Q114 指定场景通过；真库复现 Q115：无引用格式候选经普通接受或编辑后接受修改答案，仍继承支持旧答案的正式引用。AC-AI-32 与 P5 整体不签收，见 [第十八轮审计报告](AiFoundationEighteenthAuditReport.md)。

- **第十七轮审计整改（工作树）**：Q113 引用继承规则（无引用非事实候选保留原正式引用集合）+ Q114 批次/运行列表乱序守卫（`batchesRequestSeq`/`runsRequestSeq`）；全量 798 passed / 23 skipped / 234 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.50）。

- **第十七轮独立审计（工作树第十六轮整改）**：专用真库全量 796 passed / 23 skipped / 230 subtests、前端 99 passed，Ruff/compileall/vue-tsc 通过。Q111 换 chunk 与 Q112 候选请求指定路径通过；真库复现 Q113 无引用格式修正删除原有正式来源，组件交错复现 Q114 旧运行批次晚返回覆盖当前批次。P5 整体不签收，见 [第十七轮审计报告](AiFoundationSeventeenthAuditReport.md)。

- **第十六轮独立审计（工作树第十五轮整改）**：专用隔离库全量 794 passed / 23 skipped / 230 subtests，前端 97 passed，Ruff/compileall/vue-tsc 通过。Q107～Q110 指定路径通过、Q105 锁等待证据已补；独立复现 Q111 不同 chunk 二次接受后旧正式引用仍并列显示、Q112 乱序 HTTP 响应覆盖当前审核列表。P5 整体不签收，见 [第十六轮审计报告](AiFoundationSixteenthAuditReport.md)。

- **第十五轮独立审计（同一 HEAD `807765f`）**：未有新业务提交。定向真库 36 passed / 8 subtests；独立复现 Q109（同题同 chunk 二次接受，正式引用保留旧摘录）和 Q110（伪造原文摘录可提交、审批并进入正式引用）。Q107/Q108 未整改，Q105 时序证据待补，P5 整体不签收。详见 [第十五轮审计报告](AiFoundationFifteenthAuditReport.md)。

- **第十四轮整改独立审计（`807765f`）**：空隔离库升至 `042`；全量 789 passed / 23 skipped / 230 subtests、Vitest 94，Ruff/compileall/vue-tsc 通过。Q104、Q106 指定路径通过，Q105 新候选路径通过；真库对照复现 Q107：041 旧引用哈希 NULL 时，正文改写后仍可接受并写旧摘录。页面 Q108：无 run 时题库筛选不可见，跨题库查询可残留旧 batch。Q103 页面仍未签收，Q105 先审后改锁序证据待补。P5 整体不签收，见 [第十四轮审计报告](AiFoundationFourteenthAuditReport.md)。

- **第十四轮整改（Q104～Q106 + Q103 残余，判定权在审计方）**：Q104——锁后候选
  `populate_existing=True` 强制刷新 + 返回值 status 在 commit 前捕获，同 item
  accept/accept、accept/reject、单项/批量四形态真库用例（首次终态不可被改写）；
  Q105——**迁移 `041`→`042`**（`ai_proposal_citations.chunk_content_hash` 提交时哈希快照），
  `_ensure_citations_current` 按 ID 排序锁 chunk 行 + 锁内哈希比对，先改后审/先审后改
  双顺序真库用例；Q106——重复 item ID 入口拒绝（`DUPLICATE_ITEM_IDS` 422），缓存失效
  由真实成功数触发；Q103——`batch_id` 筛选（API + `GET /ai-review/batches`）、页面批次
  下拉与题库筛选。第十五轮门禁全绿：pytest 693/119/185、注入 789/23/230、
  unittest OK(117)、DRILL head 042、harness 22 项、Vitest 94。

- **第十三轮整改独立审计（`a0708ea`）**：专用隔离库全量 782 passed / 23 skipped，前端 94 passed，Ruff/compileall/vue-tsc 通过。Q98/Q99 原指定场景与 Q100～Q102 已测路径有改善；真库另复现 Q104（同候选双管理员把 accepted 覆写为 conflict）、Q105（chunk 在引用校验后改变仍写旧正式引用），SQLite 复现 Q106（重复 item ID 导致已成功写入被报为全失败且跳过缓存失效）。Q103 批次/页面题库筛选仍缺，P5 整体不签收。见 [第十三轮审计报告](AiFoundationThirteenthAuditReport.md)。

- **第十三轮整改（Q98～Q103，判定权在审计方）**：Q98——`decide_proposal` 题目行 `FOR UPDATE`
  固定锁序 + 锁内重读候选与重算哈希，批量按题目 ID 排序处理（加锁全序防死锁），真库双会话双顺序
  屏障用例钉死丢失更新路径；Q99——`_ensure_citations_current()` 前置复核（快照归属 + chunk 版本
  归属 + 绑定行 `FOR UPDATE`），失败 `CITATION_STALE`→409 零部分写入，真库禁用/解绑/重挂/恢复
  四态用例；Q100——批量端点逐项校验 `item.run_id`（`RUN_ITEM_MISMATCH`）；Q101——`proposalEdit.ts`
  容器字段 JSON 解析（Vitest 5 项）；Q102——`GET /ai-review/citations` 受控读取 + 审核页正式引用
  展示区；Q103——服务端 bank/kind/风险筛选 + runs/proposals 双分页。无新迁移（head 保持 `041`）。

- **P5 独立验收（`328be3c`）**：隔离库从空库迁移到 `041`，全量回归 769 passed / 23 skipped；合成容量基线 2/2 PASS，预设 HTTP 恢复客户端 6/6 PASS。真库复现并发审批丢失更新 Q98、解绑资料仍接受引用 Q99，另复现跨 run 批量决策 Q100；数组编辑、正式引用读取、筛选分页存在 Q101～Q103。P5 整体不签收；AC-AI-14/36 的真实模型/真实外部 Agent 完整证据待补。详见 [验收报告](AiFoundationP5AcceptanceReport.md)。

- **P5 审核链开工（代码侧完成，判定权在审计方）**：迁移 `041` 新增正式引用表
  `question_source_citations`（question_id/chunk_id 均 CASCADE、`(question_id, chunk_id, ordinal)`
  唯一、`source_version_id` 快照值；与暂存引用的 RESTRICT 语义相反 —— 正式引用随题/随 chunk 删除，
  暂存引用反过来挡删除）。服务层 `ai_review.py`：列表/详情（当前值 vs 拟改为 diff + chunk 定位预览）、
  单项决策（accept / accept_edited / reject；base hash 冲突 → 单项抛 `QUESTION_CHANGED` 且候选落
  `conflict`、批量折算 conflict）、编辑后载荷复用 after 白名单 + 嵌套结构校验 + 规则复检、
  批量决策逐项 `SAVEPOINT` 部分成功 + 风险标记候选拒绝批量接受 + 统一提交后失效统计缓存。
  REST `api/v1/ai_review.py`（§11.1 已更新为实际形状：decision 单端点 + run 级批量端点；
  `QUESTION_CHANGED`→409；不挂 AI 开关）。前端 `AdminAiReview.vue` + 路由 `/admin/ai-review`。
  测试：SQLite 13 项 + 隔离库真库 3 项全绿；vue-tsc 通过。AC-AI-29～33 代码侧就绪，待审计复核。
  生产三个 AI 开关保持 `false`。

- **AC-AI-36 真实 Agent 自主恢复演练通过（判定权在审计方）**：`scripts/mcp_agent_recovery_drill.py`
  —— 真实 uvicorn 子进程 + 独立 HTTP 客户端（每调用新连接），J1 工具面自发现（不内置 RPC 序列）、
  J2 两处真实断线注入（取页响应丢失 + 提交响应丢失：原始 socket 发送后不读响应）、
  J3 断线后仅凭 audit status + 客户端已知游标自主恢复（两次）、J4 恢复后重取为幂等重放
  （页面 redelivered + 丢失批次原样重放）、J5 收尾完整、J6 DB 级 `(question_id, kind)` 无重复候选。
  6/6 PASS，报告归档 `~/acceptance-archive/exam-system/2026-09-29-ai-recovery-drill/`。
  演练首跑暴露的三个客户端缺陷已修：漏传 `candidate.base_question_hash`（服务端逐项
  `BASE_HASH_REQUIRED` 拒绝，客户端静默继续 —— 已修并加逐项结果留痕防再犯）、
  幂等重放标记误取逐项层（`replayed` 在批次层）、种子题数不足使提交断线注入无落点（4→8 题）。

- **AC-AI-14 容量基线实测通过（Q86 容量取证；判定权在审计方）**：`scripts/ai_capacity_baseline.py`
  在隔离测试库上服务端造数 10,000 资料 / 100,000 chunks / 2560 维 halfvec（1000 条随机向量池）
  + 余弦 HNSW 重建。检索基线（`search_ms`，n=50）：**semantic P50 13.98ms / P95 15.93ms**
  （AC 阈值 500ms 的 3%）、keyword P95 353ms、hybrid P95 401ms（ILIKE 全表扫描，如实记录）；
  stub 模型延迟下界 P50 5.0ms / P95 6.2ms（真实模型实测仍归 AC-AI-09）。Q86：单 run 累计
  200 批 × 5 项 = 1,000 候选，`get_audit_status` P50 13.3ms / P95 15.9ms、tracemalloc 峰值
  ≤0.057MB（单条聚合路径证据）、`finish` 34.5ms completed。施工中发现并修复
  `_semantic_candidates` 两个规划器坑（范围过滤与距离排序同 SQL 退化为全表距离计算；
  `ORDER BY distance` 带 tie-break 排序键使索引序匹配失效——纯单表也 Seq Scan），改为
  「单表索引序前缀 + PK 批量版本归属 + 应用层 scope 过滤 + 单调加宽（`hnsw.ef_search`
  随批提升）」，语义与先过滤再排序一致（Q76 不变），30 倍提速；回归 67+20 passed。
  报告归档 `~/acceptance-archive/exam-system/2026-09-29-ai-capacity-baseline/`。
  ⚠️ 合成随机向量 + 单机隔离库口径；真实生产数据量与真实模型延迟待外部输入后复测。

- **第十二轮整改验收**：对 `ff1d0aa` 的 Q97 双连接屏障及 PID 绑定独立复核并在隔离 PostgreSQL 上执行 P4 真库文件 18 passed、全量回归 753 passed / 23 skipped，Ruff/compileall/vue-tsc 通过。Q97 按第十二轮补证判据验收通过；语句中场景只有一题变动，不能单独证明一般多题情况下无混合快照，见 [验收报告](AiFoundationTwelfthFixAcceptanceReport.md)。AC-AI-21～28 其他能力与 AC-AI-36 真实 Agent 自主恢复继续分别验收，生产 AI 开关保持 `false`。
- **验收证据限度收口（双题反向移库）**：按验收 §3 建议把场景 3 升级——屏障事务在成员 `INSERT … SELECT` 等待窗口内同一事务提交 93005 移出 BANK、93999（id 更大）移入 BANK（成为新上界），成员集合**精确断言**为 {93001, 93005}（启动快照）与 {93001, 93999}（移库后快照）二者之一，任何混杂形态直接失败。多题并发变动下的「无混合快照」由此获得独立确定性证据。无新迁移（head 保持 `040`），门禁归档 `~/acceptance-archive/exam-system/2026-09-29-ai-twelfth-fix2/` 全绿。生产三个 AI 开关保持 `false`。

- **第十二轮审计**：复核 `c470269` 的 Q96～Q97 整改，报告见 [AiFoundationTwelfthAuditReport.md](AiFoundationTwelfthAuditReport.md)。条件过期更新及真库三分支证据支持 Q96 原缺陷代码侧关闭；取页/提交/收尾的双顺序锁竞争取证已补强，Q95 启动移库交错尚未确定性证明，Q97 仅部分补证。P4 整体与 AC-AI-36 真实 Agent 自主恢复判定暂缓，生产 AI 开关保持 `false`。本轮未独立运行测试或连接数据库。
- **第十二轮整改（Q97 启动快照缺口补证）**：锁等待观测 `_wait_for_blocked_session` 升级**双身份绑定**——`expected_blocker_pid`（等待者的 `pg_blocking_pids` 必须包含持锁方连接 `pg_backend_pid()`）+ `blocked_table`（等待者的未授予锁必须落在目标表上），Q93 时序 A/B 与 Q94 两个分支的四处调用点全部绑定持锁方 PID。新增 `test_start_snapshot_move_commit_barriers_on_postgres` 三场景确定性双连接屏障（替换 `len(moves)>0` 时间碰撞取证）：移库提交分别落在成员 `INSERT … SELECT` **前**（`LOCK TABLE ai_audit_runs IN SHARE MODE` 挡 run 行 INSERT，成员精确等于移库后快照 {93001}）、**后**（非成员题行锁事务横跨 start_run，成员保持启动快照 {93001,93005}）、**语句中**（`LOCK TABLE ai_audit_run_questions IN SHARE MODE` 挡成员插入本身，成员必为某一个完整快照——语句级快照原子性），总数/上界从成员行派生逐项相等，线程零异常且不卡死。无新迁移（head 保持 `040`）。tests/ai 真库 **18 项全绿**。AC-AI-21～28 逐条签收与 AC-AI-36 真实 Agent 续跑判定权在审计方；Q86 容量基线仍归 AC-AI-14。生产三个 AI 开关保持 `false`。

### 2026-09-28

- **第十一轮审计**：复核 `5135c79` 的 Q93～Q95 整改及隔离库归档，报告见 [AiFoundationEleventhAuditReport.md](AiFoundationEleventhAuditReport.md)。正常运行路径共用 run 锁、启动总数从成员表派生均有实现；新增 Q96（惰性过期在锁前基于旧状态提交，可能覆盖并发终态/活动时间）与 Q97（新增并发用例缺少确定性交错取证）。AC-AI-21～28 整体及 AC-AI-36 真实 Agent 自主恢复判定暂缓，生产 AI 开关保持 `false`。本轮未独立运行测试或连接数据库。
- **第十一轮整改（Q96 代码侧关闭、Q97 已补证）**：惰性过期（§5.7 的 7 天无活动 → expired）改**条件 UPDATE**——`WHERE status='running' AND last_activity_at=:读到的值`，冲突后刷新按最新状态判断：取页/收尾/候选提交/status/同键重放全部经由的锁外 `_own_run` 路径从此不可能把并发提交的终态覆盖回 expired，也不会误过期刚恢复活跃的运行（Q96）。并发用例全部改确定性交错：`pg_blocking_pids` 锁等待观测替代 sleep 碰时间、两种获锁顺序均覆盖并核对响应与最终行、工作线程异常显式收集、移库账目记录（Q97）。真库新增 Q96 三分支用例（tests/ai 真库 **17 项全绿**）。无新迁移（head 保持 `040`）。门禁归档 `~/acceptance-archive/exam-system/2026-09-28-ai-eleventh-fix/` 全绿（含 T11 断线续跑复跑不回退）。AC-AI-21～28 整体与 AC-AI-36 真实 Agent 续跑判定权在审计方；Q86 容量基线仍归 AC-AI-14。生产三个 AI 开关保持 `false`。

- **第十轮审计**：复核 `35124c9` 的 Q88～Q92 整改、迁移 `040`、真库并发用例和 T11 真实 HTTP 断线归档，报告见 [AiFoundationTenthAuditReport.md](AiFoundationTenthAuditReport.md)，新增 Q93～Q95。取页锁前状态判定、候选提交与收尾的跨接口互斥、启动成员/总数快照一致性仍需整改。AC-AI-21～28 整体及 AC-AI-36 真实 Agent 自主恢复判定暂缓，生产 AI 开关保持 `false`。本轮未独立运行测试或连接数据库。
- **第十轮整改（Q93～Q95 代码侧关闭）**：§10.2 取页/收尾/候选提交统一到 `_lock_run`（run 行 `FOR UPDATE` + 刷新）事务边界——`get_audit_page` 状态判定移到**锁后**（等锁期间被并发收尾的运行同样 `RUN_CLOSED`，Q93）；`submit_proposals` 在重放检查前取同一行锁（收尾先提交时新键 `RUN_CLOSED` 且零落库、提交先完成时收尾统计必然包含它、同键重放在 closed 后仍可用，Q94）；`start_run` 启动快照**单语句化**——上界子查询与成员行同语句取得，`snapshot_question_count`/`max_question_id` 从实际插入的成员行派生，冻结总数恒等于成员行数（Q95）。无新迁移（head 保持 `040`）。真库新增 4 项用例（收尾/取页两种获锁顺序、提交-收尾串行化 + 同键重放、并发移库快照一致性）。门禁归档 `~/acceptance-archive/exam-system/2026-09-28-ai-tenth-fix/`：pytest 默认 666+/104、注入隔离库 747+/23（tests/ai 真库 16 项全绿）、DRILL PASSED（head 040）、迁移车道 4 passed、MCP harness 22 项 PASS（T11 不回退）。AC-AI-21～28 整体与 AC-AI-36 真实 Agent 续跑判定权在审计方；Q86 容量基线仍归 AC-AI-14。生产三个 AI 开关保持 `false`。

### 2026-09-26

- **第九轮审计**：复核 `23a4801` 的 Q82～Q87 整改、迁移 `039`、隔离 PG 用例与归档日志，报告见 [AiFoundationNinthAuditReport.md](AiFoundationNinthAuditReport.md)，新增 Q88～Q92。指定修复及门禁归档有对应证据；终态取页、并发游标、失败收尾事务、题目成员快照和真实 HTTP 丢包取证仍有缺口。AC-AI-21～28 整体及 AC-AI-36 真实续跑判定暂缓，生产 AI 开关保持 `false`。本轮未独立运行测试或连接数据库。
- **第九轮整改（Q88～Q92 代码侧关闭）**：§10.2 取页加 `running` 终态门控（completed/expired 一律 `RUN_CLOSED`，Q88）与同 run `FOR UPDATE` 并发行锁（任一成功响应的 cursor 不失效，Q89）；finish 完整性判定先于任何状态赋值 + MCP 分发层 `ToolInputError` 路径先回滚再写审计（失败收尾不改游标，Q90）；§5.7 快照从「冻结总数」升级为「冻结**成员**」——迁移 `039` → **`040`**（新增 `ai_audit_run_questions` 成员快照表，expand-only，旧行回填；无题目外键，删除/移库后成员行保留供 missing 披露），取页/计数/完整性全按成员快照（Q91）；实测 harness 新增 T11 真实 HTTP 断线续跑六步取证（原始 socket 发送后不读响应断开 → status 轮询确认点前移 → 旧 cursor 幂等重取 → 确认后空页 → finish completed，证据入报告 JSON `audit_resume`；harness seed 改双令牌）（Q92）。门禁归档 `~/acceptance-archive/exam-system/2026-09-26-ai-ninth-fix/` 全绿：pytest 默认 666/104/185、注入隔离库 747/23/222、迁移演练 DRILL PASSED（head 040）、迁移车道 4 passed、MCP harness **22 项 PASS**。AC-AI-21～28 整体与 AC-AI-36 真实 Agent 续跑判定权在审计方；Q86 容量基线仍归 AC-AI-14。生产三个 AI 开关保持 `false`。

### 2026-09-25

- **第八轮审计**：复核 `ad2bf66` 的 Q75～Q81 整改与施工归档，报告见 [AiFoundationEighthAuditReport.md](AiFoundationEighthAuditReport.md)，新登记 Q82～Q87。Q75/Q76/Q78/Q79/Q80 的指定路径有代码与既有证据；Q77 的丢页续跑、Q81 的完整清理仍有缺口。Ruff 原始日志报 3 个 F401，与施工台账原“全绿”记录不符，已在台账 §3.31 更正。AC-AI-21～28 保留已测路径、整体判定暂缓，AC-AI-36 受 Q82 影响。生产三个 AI 开关保持 `false`；本轮未独立运行测试或连接数据库。
- **第八轮整改（Q82～Q87 代码侧关闭）**：§10.2 游标改**确认制**——服务端进度只在确认点推进，响应丢失时旧游标幂等重取同一页（`redelivered=true`），finish 同游标重试幂等返回原终态（`replayed=true`）；§5.7 运行启动时**冻结**快照题目总数，删除/移库以 `missing_question_count` 单独披露、完整性按现存未读数判定；§10.2 统计在 PostgreSQL 上改单条聚合（`count(*) FILTER` + `jsonb @>`），不物化候选行；§5.8 候选 `after` 增加嵌套结构校验（options 键/值、tags 元素）；§5.9 实测 harness 令牌改 `mcp_live_` 前缀命名空间标记 + 候选链按引用依赖先清。迁移 `038` → **`039`**（`ai_audit_runs` 加 `confirmed_cursor_question_id` 与 `snapshot_question_count`，expand-only）。门禁与证据见台账 §3.33。

### 2026-09-24

- **Q75～Q81 整改落地**（按第七轮审计 §4 指定顺序，台账 §3.31）：Q75 —— `_live_counts` 去掉对 `json` 列的 GROUP BY，改为服务层计数，`checked_count`/跳过解析数改为真实 COUNT（新增 `snapshot_question_count`）；Q76 —— `resolve_scope` 新增 `snapshot_strict`（快照即范围、候选与排名前生效、不回查实时绑定），search/read 对停用资料语义统一（已启动运行按快照可用、新运行两者 unavailable）；Q77 —— 游标服务端单调化（倒退/跳页/伪造 finish 一律 `INVALID_CURSOR`），完整性基于计数、`partial` 严格布尔；Q78 —— 批次/条目 flush 冲突纳入事务处理（条目 SAVEPOINT 化改报 duplicate），逐项结果持久化到 `ai_proposal_batches.item_results`（**迁移 `038`**）后原样重放，同键重放先于 `RUN_CLOSED`；Q79 —— `after` 白名单 + 应用到原题副本复检（新问题 error / 原有问题 warning），`before` 快照由服务端构造、客户端伪造值忽略；Q80 —— `docs/DEVELOPMENT.md` 补 P4 章节；Q81 —— 实测 harness 改 `purge_script_owned()` 定向清理 + 随机后缀题库，外部行不变有测试。**真库闭环复验**：`tests/ai/test_ai_mcp_audit_live.py` 6 项全绿（start→分页→search/read→validate→混合批次→status→finish→重放 + 双连接屏障并发幂等）。生产三个 AI 开关保持 `false`。
- **第七轮审计**：新增 [AiFoundationSeventhAuditReport.md](AiFoundationSeventhAuditReport.md)，登记 Q75～Q79；Q72～Q74 指定整改维持关闭。P4 的 26 项新增测试在 SQLite，既有真库用例未覆盖候选提交后的 status/finish 及双连接幂等；AC-AI-21～27 完整判定暂缓，AC-AI-28 的已实现部分待复验。本轮仅静态复核代码和施工归档，未独立重跑。工程文档的 P4 API/head 漂移已登记 Q80；MCP 演练的测试库全表清理已登记 Q81。生产三个 AI 开关保持 `false`。
- **P4 开工：审计运行与候选提交**（迁移 `037`，台账 §3.29）：四张新表（runs/batches/items/citations，expand-only，引用对 chunk 用 RESTRICT）；工具面扩至 10 个——`start_bank_audit`（resume key 幂等 + 三重快照）/`get_audit_page`（稳定分页 + §9.1 确定性规则，围栏代码块不报）/`validate_question_candidate` + `submit_audit_proposals`（**两层同源校验**：无原文时 factual/answer/generate/revise 双层拒绝 `SOURCE_UNAVAILABLE_FOR_KIND`，引用类必须携带快照内 citation `SOURCE_CITATION_REQUIRED`；批次/条目**双幂等**唯一索引兜底）/`get_audit_status` + `finish_bank_audit`（服务端重算统计、未遍历到上界必须显式 partial）；`search_bank_sources`/`read_source_chunks` 按 §10.2 **收紧为 run 快照**（AC-AI-26 成为机制）；scope 层级 `proposals:write ⊃ questions:read ⊃ sources:read`（sources:read 钥匙提不了候选，AC-AI-20 机制基础）；run 属主校验（他人 run 一律 RUN_NOT_FOUND）；惰性过期（7 天无活动 → expired 只读保留）。AC-AI-21～27 自动化测试 SQLite + 真库双车道全绿（新增 26 项），**完整判定待下一轮审计复核**。生产三个 AI 开关保持 `false`。
- **MCP 自由接入实测**（外部 Agent 场景，台账 §3.28）：独立子代理只获得端点+令牌+自然语言任务（不给工具名/参数/源码），自主完成 initialize → tools/list → resolve_bank → 五态上下文 → hybrid/keyword 检索 → 范围内 chunk 读取 → 报告产出，10 次 RPC 全闭环；试探未知工具得 -32601（负路径属实），审计 ok=6/denied=2 与客户端 trace 对账一致，引用 chunk 全部在绑定版本内、令牌零泄露。归档 `~/acceptance-archive/exam-system/2026-09-24-mcp-agent-free/`。观察记录给 P4：能力矩阵（5 项）与只读工具暴露（4 个）的差距在 `start_bank_audit` 等工具落地后闭合；hybrid 在 keyword 腿 0 命中时退化为纯语义且 `degraded=false`。生产三个 AI 开关保持 `false`。
- **MCP 服务 Agent 实测**（新增 `scripts/mcp_agent_live_test.py`）：由子代理执行——真实 uvicorn 子进程（`app.main:app`，注入 `MCP_ENABLED/AI_SOURCE_ENABLED/AI_EMBEDDING_ENABLED` 与桩 embedding 地址）+ 桩 embedding 服务 + urllib JSON-RPC 客户端（进程外真实 HTTP，非 TestClient），T1～T10 共 15 项判定全 PASS：initialize 协议握手、tools/list 四工具、resolve_bank 名称/ID 双路、五态上下文、keyword/hybrid 检索非降级、范围内/越界 chunk 读取、401/-32601/-32602/503 负路径、审计 ok=7/denied=5。证据归档 `~/acceptance-archive/exam-system/2026-09-24-mcp-agent-live/`，台账 §3.27。**边界**：桩 embedding 只证调用链不证语义质量（AC-AI-09 仍待真实 llama.cpp）；实例仅绑 127.0.0.1；生产三个 AI 开关保持 `false`。
+- **Q72～Q74 整改落地**（本轮施工复评）：`ai_fullchain_drill.py` 入口在创建 engine/启动 worker 之前强制 `guard.check_database_target` + `check_storage_root`（负向用例 `test_fullchain_drill_guard.py` 7 项取证）；`force_stale` 限定单行；持锁/非持锁冻结拆成两条确定性演练——持锁分支实测拨过期被行锁阻塞 2.0s（`LockNotAvailable`）后释放恢复；判定 FAIL 保留现场并把 worker 日志拷进归档。重跑 **14 项判定全 PASS**（归档 `~/acceptance-archive/exam-system/2026-09-24-ai-fullchain-drill/`），AC-AI-03/08 恢复无保留判定。生产三个 AI 开关保持 `false`。证据见 [`AiFoundationProgress.md`](AiFoundationProgress.md) §3.26。
 - **本轮施工复评**：新增 [AiFoundationRoundAssessment.md](AiFoundationRoundAssessment.md)，登记 Q72～Q74。全链路演练 10 项实际路径 PASS 保留；AC-AI-03 的 Python 直接入口隔离守卫待补，AC-AI-08 的持锁冻结分支未覆盖，完整覆盖判定暂缓。生产三个 AI 开关保持 `false`；本轮只读审查脚本与归档，未独立重跑测试。
+- **AC-AI-08 完整判定通过**：新增 `scripts/ai_fullchain_drill.sh` + `scripts/ai_fullchain_drill.py`，在隔离测试库上以真实 worker 进程（`python -m app.ai_worker`）+ 本地桩 embedding 服务（OpenAI 形状、确定性 2560 维）完成双 worker 全链路故障注入演练——击杀/冻结接管恰好一次、失败隔离（`SOURCE_TEXT_NOT_FOUND`）、长任务心跳监护（heartbeat 实测前进且不被重领）、双 worker 并发分担，10 项判定全 PASS。证据归档 `~/acceptance-archive/exam-system/2026-09-24-ai-fullchain-drill/`，台账 §3.24。生产三个 AI 开关仍保持 `false`（启用另有真实 Embedding/容量/HTTPS 前置）。
 - 第五轮审计复核 `74cf173`，新增 [AiFoundationFifthAuditReport.md](AiFoundationFifthAuditReport.md)；Q70/Q71 指定整改代码侧维持已关闭，AC-AI-08 完整判定继续暂缓。本轮只核对代码、测试与施工归档，未独立重跑测试。
+- **Q70～Q71 整改落地**（第四轮审计）：`assert_leased()` 新增 `lock=True` 持锁核验（`SELECT … FOR UPDATE`，锁持有到提交，`SKIP LOCKED` 令核验后接管不可达）；`process_extract` 四个业务事务边界持锁，`process_index` 批前早停 + 每批 upsert 前持锁（锁不跨越嵌入调用），置 indexing/ready 前持锁；`_mark_failed` 移除内部 rollback，失败落账改为「先回滚、再新事务持锁重验」；`_resolve_existing()` 先查硬冲突后判同族复用，交接窗口 reindex 恢复 409 契约。8 项新测试（SQLite/API/真库双连接双屏障）。证据见 [`AiFoundationProgress.md`](AiFoundationProgress.md) §3.22。
 - 第四轮静态审计复核整改提交 `79c3222`，新增 [AiFoundationFourthAuditReport.md](AiFoundationFourthAuditReport.md)，登记 Q70～Q71，更新 AC-AI-08 的验收边界；本轮未运行测试或连接数据库。
+- **Q65～Q69 整改落地**：业务写入纳入租约（`assert_leased()` + `LeaseLostError`，`process_extract`/`process_index` 每个业务事务边界前核验，向量逐批检查）；任务冲突模型改为「复用/冲突」—— index 与抽取族互为硬冲突（`AiJobConflictError` → 409 `AI_JOB_CONFLICT`），「抽取成功 → 排索引」交接由 `ignore_job_ids` 豁免，`process_index` 加执行层忙碌守卫（`AI_JOB_VERSION_BUSY` 让位重试）；上传竞争失败转结构化 422；匿名 MCP 审计白名单化（协议方法名之外一律 `(unparsed)`）；工具 SQL 异常先回滚再审计、审计不可落库记运维日志。证据见 [`AiFoundationProgress.md`](AiFoundationProgress.md) §3.20。
+
 - 第三轮静态审计复核整改提交 `c359979`，新增 [AiFoundationThirdAuditReport.md](AiFoundationThirdAuditReport.md)，登记 Q65～Q69；本轮未运行测试或连接业务数据库。

- 第二轮静态审计复核 `36bb039`，新增 [AiFoundationReauditReport.md](AiFoundationReauditReport.md)，登记 Q59～Q64；本轮未运行测试或连接业务数据库。
- **Q59～Q64 整改落地（与迁移 `036` 同提交）**：任务领取加 `claim_token` 租约（Q59）；同冲突组任务对同一版本至多一条在途 —— `enqueue_exclusive()` + 部分唯一索引 `uq_ai_jobs_active_extract` / `uq_ai_jobs_active_index`（Q60）；资料创建与版本登记同事务（Q61）；`/mcp` 鉴权提前到协议分类之前、畸形 `params`/`bank_id` 结构化拒绝并补审计（Q62/Q63）；AC-AI-05 判据拆分修订（Q64，§16.2）。

### 2026-09-23

- P0 收工：新增隔离 pgvector 测试库（`docker-compose.ai-test.yml`）与入口守卫
  （`scripts/ai_test_env.sh`），隔离性由脚本守卫**强制**而非口头约定（AC-AI-03）。
- 新增迁移/降级演练 `scripts/ai_migration_drill.sh`，判据按 §14.2 定为 a/b/c/d 四条，
  空库 `030 → 029 → 030` 往返通过（支撑 AC-AI-01 前半句）。
- 新增测试隔离守卫 `backend/tests/ai/guard.py`、文件存储临时根 `backend/tests/ai/storage.py`
  及 35 项单测（含全部负路径；真库用例需 `AI_TEST_DATABASE_URL`，默认跳过）。
- 落地 §14.1 的 4 个配置项（`AI_SOURCE_ENABLED` / `AI_EMBEDDING_ENABLED` / `MCP_ENABLED` /
  `SOURCE_STORAGE_ROOT`），其余 8 项随使用它们的阶段一起落地；三个开关默认 `false`。
- §19 表格「llama.cpp 与 pgvector」由「未施工」调整为「P0 环境就绪，功能未施工」，
  并注明 AC-AI-09 未通过的原因（缺远端服务地址与**实测**维度）。
- **§14.2 的「构建等效内部镜像」已落地**：新增 `docker/pgvector-pg16-alpine/`（多阶段构建，
  底座摘要与 pgvector 源码 sha256 均固定，`--provenance=false` 保证镜像 ID 恒定）
  与 `scripts/pg_base_image_ab.sh`（生产底座 vs 候选镜像的 A/B 对照，源库只读）。
  实测 **A/B PASSED**、三方排序语义逐项一致。**该镜像尚未被任何 compose 引用** ——
  接线属发布变更，须与 AI 迁移一起走。
- 详细实测记录、门禁基线与 AC 映射见台账 `AiFoundationProgress.md`。
- **P1 完成**（提交见台账 §7.4）：
  - 迁移 `031_ai_source_library.py` 建出 §5 的五张表（含 `source_documents.current_version_id`
    的循环外键，用 `use_alter` 延后创建）。既有迁移演练 `ai_migration_drill.sh` 通过：
    head `031`、公有表 19 → 24、`031 → 030 → 031` 往返干净。
  - 新增 `app/services/source_storage.py`：**内容寻址**存储键（`sha256/<前2位>/<64位>.<ext>`）、
    扩展名/声明 MIME/魔数与容器结构**三重校验**、DOCX 的 OOXML 成员校验（换个扩展名的 ZIP 不算 DOCX）、
    解析前的 ZIP 炸弹元数据检查、原子写入 + 损坏自愈。
  - 新增 `app/services/source_extract.py`：PDF 按页抽取（locator 为页码，**不跨页合并**）、
    DOCX 按标题/段落/表格单元格抽取（locator 含表格号与行列）、按 §6.3 分块（目标 1000 字、
    重叠 150 字、标题强制开新块），并用**归一化内容哈希**保证重跑时未变化的 chunk 保留原 ID。
  - 新增 `app/services/ai_jobs.py`：`SELECT … FOR UPDATE SKIP LOCKED` 领取、心跳过期回收、
    每条任务独立事务、`JobOutcome.status` 由计数**推导**（避免自相矛盾的状态）、进度只写真实计数。
  - 新增 `app/api/v1/source_documents.py`（§11.1 资料库子集，含新增的
    `GET /banks/{id}/source-versions` 与 `GET /source-document-versions/{id}/chunks`）与
    `app/schemas/source_document.py`；错误统一 `{detail:{code,message,context}}`。
  - 新增前端「AI 资料库」页面 `AdminSourceLibrary.vue`（路由 `/admin/source-library`）：
    上传、版本历史、失败原因与重试、服务端真实进度、分块 locator 查看、题库绑定。
  - 依赖新增 `pypdf==6.19.0`（BSD-3-Clause，纯 Python）；`uv.lock` 已同步，
    并在 `UV_DEFAULT_INDEX=https://pypi.org/simple/` 下核对过"只有 pypdf 变"。
  - 门禁：`pytest` 382 passed / 40 skipped（注入隔离库后 399 passed / 23 skipped）、
    `unittest discover` 418 OK（21 skipped）、`ruff check app tests ../scripts` 全绿、
    前端 `vue-tsc` 退出 0、`vitest` 89 passed、`vite build` 成功。基线对比见台账 §3.11。
  - **仍未做**：compose 仍引用原 `postgres:16-alpine`（接线属发布变更）；未合并回 `main`。
- **AC-AI-02 判通过：关着开关跑一遍，并修掉两处「开关形同虚设」**（台账 §3.12）：
  - 新增 `scripts/ai_switch_off_smoke.sh`：全新空库 + 三个开关全 `false` 起应用，
    由应用**自己的 lifespan** 跑到 head；断言健康检查、管理员登录与强制改密、
    用户/题库/公告健康全部可用，且五张 AI 表与 `vector` 扩展在运行结束后仍在。
    **SMOKE PASSED**。
  - 新增迁移 `032_ai_enable_pgvector_extension.py`：`create extension if not exists vector`；
    `downgrade()` **有意留空**（§14.2：回滚不删 extension）。单开 revision 而不并进 `031` ——
    `031` 已推送，同版本号配不同内容会让已建库的 `alembic_version` 说谎。
  - 新增 `app/core/features.py`：`AI_SOURCE_ENABLED` 接到资料库路由的 **router 级依赖**，
    关掉即整块接口 503 + `FEATURE_DISABLED`；前端页面同步降级成一条说明并停掉轮询。
  - 修掉两个此前被遮住的真问题：**(1) 扩展无人负责创建** —— `031` 不建、compose/entrypoint/部署脚本
    也都不建，只有验证脚本在手工建，而演练里那句「预装扩展」恰好把「迁移到底建不建扩展」
    这个真问题遮住了；**(2) 三个开关在 `backend/app` 全树零处被读**，路由又是无条件注册的，
    于是 §14.2 的「应用回滚靠关开关完成」在机制上是空的。`ai_migration_drill.sh` 相应改为
    「先确认没有扩展、再由迁移建出」，判据 b 由此实测的正是 `032` 的空操作降级不会删掉扩展。
  - 门禁：`pytest` **387 passed / 40 skipped**（注入隔离库后 **404 / 23**）、
    `pytest tests/ai` **160 passed**、`unittest discover` **423 OK（21 skipped）**、
    `ruff check app tests ../scripts` 全绿、`compileall` rc 0；前端 `vue-tsc` 退出 0、
    `vitest` **89 passed**、`vite build` 成功。迁移演练 **DRILL PASSED**（head `032`）。
    （本段数字取代上一段 P1 条目里的旧计数。）
  - ⚠️ 由此新增一条**发布顺序约束**：`032` 要求底座已带 pgvector 制品，所以「换镜像」必须与
    AI 迁移同批发布且**先换镜像**。compose 仍未接线、仍未合并回 `main`，生产三个开关保持 `false`。
- **P2 服务层完成（embedding 与混合检索，台账 §3.13）**：
  - 迁移 `033_ai_embedding_tables.py`：`embedding_profiles`（部分唯一索引保证至多一个 active）
    与 `chunk_embeddings`（`halfvec(2560)` + `halfvec_cosine_ops` HNSW，`m=16/ef_construction=64`）。
    **实测 `vector(2560)` 建不出 HNSW**（`column cannot have more than 2000 dimensions`），
    §5.5 选 `halfvec` 是硬约束；半精度往返误差实测 `1.208e-04`。HNSW 索引以原生 SQL 建立
    （声明式 API 表达不了 `USING hnsw (列 opclass)`）。
  - `app/services/ai_embedding.py`：OpenAI 兼容客户端（stdlib `urllib`，无新依赖），
    维度探针、批量嵌入、可重试/不可重试错误分型（九个 `EMBEDDING_*` 编码）；
    `EMBEDDING_BASE_URL` 无默认值 —— 未配置返回 `EMBEDDING_NOT_CONFIGURED` 而不是假装可用。
  - `app/services/ai_search.py`：keyword / semantic / hybrid（RRF k=60），查询限定 bank ID 与
    快照版本**交集**（只交不并）、默认 8 / 上限 20、有界摘录、`degraded` 带原因码、
    `embedding_ms` / `search_ms` 分开记录。降级不对称已文档化并断言：keyword 容忍 stale，
    hybrid 降级，semantic 抛 `SourceUnavailable` —— 语义腿永不静默变成关键词腿。
  - `app/services/ai_indexing.py`：profile 创建/原子激活（先清后设 + 部分唯一索引兜底）、
    先探针后写、按批提交（崩溃保留已完成批次，版本只在全部成功后 `ready`）、
    重建不动版本状态（旧 profile 继续服务，新索引验完再原子切换 —— §5.5 回滚语义落在机制上）。
  - §14.1 六个 `EMBEDDING_*` 配置项落地三处同步（`config.py` / `.env.example` /
    Compose / `docs/DEVELOPMENT.md`）。
  - 门禁：迁移演练 **DRILL PASSED**（head `033`、public 表 24 → 26、判据 a/b/c/d 全过）；
    `pytest` **470 passed / 59 skipped**（注入隔离库后 **506 passed / 23 skipped**，
    19 项真库用例全绿）；`unittest discover` **525 OK（57 skipped）**；
    ruff / compileall 全绿；前端 `vue-tsc` 退出 0、`vitest` **89 passed**、build 成功。
  - **仍未做 / 不可判通过**：llama.cpp base URL 与**实测**维度（AC-AI-09）、
    容量基线（AC-AI-14，10,000 资料 / ≥100,000 chunks、P95 < 500ms）；
    compose 接线与合并 `main` 的约束不变。
- **P3 MCP 只读面完成（台账 §3.14）**：
  - 迁移 `034_ai_mcp_tokens.py`：`mcp_access_tokens`（只存 SHA-256 哈希 + 展示前缀，
    明文仅创建响应出现一次）与 `mcp_audit_events`（调用者/工具/资源 ID/状态/耗时/
    返回条数 —— 字段即白名单，AC-AI-19 的形状保证；`token_id` 对令牌行
    `ON DELETE SET NULL`，物理删除令牌时审计历史幸存）。
  - `/mcp` 端点：**手写的最小 JSON-RPC Streamable HTTP**（零新依赖；决策理由见
    台账 §3.14 —— 官方 SDK 的 SSE/OAuth/会话在局域网第一阶段用不上，
    而工具白名单用 schema 表 + dict 分发可逐条测试）。无状态服务器，
    响应一律 `application/json`。`MCP_ENABLED` 已接闸门（503 + `FEATURE_DISABLED`），
    关掉开关 MCP 功能面整体消失、令牌与审计原样保留（§14.2 回滚口径）。
  - 四个只读工具：`resolve_bank`（重名 `ambiguous`，AC-AI-16）、
    `get_bank_ai_context`（§8.1 五态 + §8.2 能力矩阵）、`search_bank_sources`
    （无资料返回结构化 `unavailable` 而非空结果，§8.3）、`read_source_chunks`
    （一次 ≤20、仅限绑定版本；越界统一 `out_of_scope` 不给探测信号，AC-AI-18）。
    ⚠️ P3 的 search/read 输入是 `bank_id`（题库绑定即边界）；`run_id` 快照限定属 P4。
  - 鉴权链：闸门 → Bearer（`MALFORMED`/`UNKNOWN`/`REVOKED`/`EXPIRED` 四种稳定 reason）
    → scope 检查（`sources:read`）。**鉴权失败也写审计，但响应与审计均不回显令牌
    的任何部分**。令牌默认 30 天有效期，永不过期须显式选择。
  - 令牌管理 REST（管理员 + 闸门）与前端「MCP 访问」页
    （`AdminMcpAccess.vue`，明文一次性弹窗、撤销确认、503 降级为说明）。
  - 门禁：迁移演练 **DRILL PASSED**（head `034`、public 26 → 28 表）；
    关闸烟测 **SMOKE PASSED**（空库 → `034`）；`pytest` **528 passed / 71 skipped**
    （注入隔离库 **576 / 23 skipped**，31 项真库用例全绿）；`unittest discover`
    **594 OK（69 skipped）**；ruff / compileall 全绿；前端 vue-tsc 0、
    vitest **89 passed**、build 成功。
  - **仍未做**：审计运行工具（P4）；经 Nginx + 内部 CA 的 HTTPS 暴露属部署侧，
    compose 未接线；未合并回 `main`。

- 2026-09-23 静态审计形成 [AiFoundationAuditReport.md](AiFoundationAuditReport.md)，发现 Q51～Q58；详细现象、诊断和建议方案登记于 FutureImprovements.md。本轮未重新运行测试或连接业务数据库。

#### 2026-09-23 审计整改（Q51～Q58 全部代码侧关闭，head `034` → `035`）

- **§6.1 原件持久化**：新增独立具名卷 `source_documents`，`backend` 与新的 `worker` 服务
  挂到同一个 `${SOURCE_STORAGE_ROOT}`；新增 `scripts/ai_compose_assert.sh` 断言
  **渲染后**的生效配置，并接进 `ai_switch_off_smoke.sh` 的收尾判据（Q51）。
- **§5.6 真实消费者**：新增 `backend/app/ai_worker.py` 与 Compose `worker` 服务
  （`ai-worker` profile），按 `job_type` 分派、抽取成功后按三条闸门排索引任务；
  `supervise_heartbeat()` 用独立会话每 30 秒续心跳（Q52）。
- **§5.6 与 §6.2 的耗时归属**：`…/process` 与 `…/reindex` 只跑廉价探针，
  响应字段改为 `probed_page_or_block_count`；warnings 落到迁移 **`035`** 的 `ai_jobs.warnings`
  （JSON），管理端新增提示面板（Q53）。
- **§6.3 内容归属**：跨资料同内容在**创建资料之前**即拒绝（`SOURCE_CONTENT_ALREADY_EXISTS`），
  同一资料内仍幂等复用；版本号取号前 `SELECT … FOR UPDATE` 锁 document 行，
  唯一冲突翻成带码错误且不删内容寻址文件（Q54、Q58）。
- **§7 读取边界与审计**：`read_source_chunks` 改为与检索共用 `bank_source_state()`；
  鉴权失败一律写固定匿名标记，参数形状错误与未知方法补 `denied` 审计（Q55、Q56）。
- **§5.5 覆盖核验**：`activate_profile()` 启用前核验"每条 chunk 都有向量 +
  `text_hash` 与当前模板一致"，`bank_source_state()` 改为逐版本/逐块判定（Q57）。
- 门禁基线：pytest 默认 **566 / 79 skipped / 148 subtests**、注入隔离库 **378 / 83**、
  unittest **Ran 641 — OK (skipped=77)**、ruff + compileall 全绿、前端 vue-tsc + Vitest 89 + build 全绿；
  `ai_migration_drill.sh`（head `035`）与 `ai_switch_off_smoke.sh` 均通过。
  逐条判据与实测记录见台账 §3.16，原始输出归档于
  `~/acceptance-archive/exam-system/2026-09-23-ai-audit-fix/`。
- **仍未关闭**：内部 HTTPS、真实 Embedding 实测（AC-AI-09 不判通过）、容量基线（AC-AI-14）、
  P4 审计运行工具（AC-AI-20）、pgvector 等效镜像接线 compose。生产三个开关保持 `false`。

### 2026-09-22

- 记录施工授权与施工位置（§1.1）：AI 基础建设自 P0 起在独立分支 `feature/ai-foundation` 施工，
  `main` 发布线的 R11-S3 冻结项与 Alembic head `030` 不变。
- 明确迁移边界：分支上的新 revision 合回 `main` 前必须先完成 R11-S3 外部验收并重新导出发布包。
- 文档状态由「规划完成，尚未施工」更新为「规划完成；P0 施工中（分支）」。
- 新增 §18 风险 8：换数据库镜像会静默改变文本排序语义（P0 实测发现，含处置要求）。
- 新增施工台账 `AiFoundationProgress.md`，§19 指向该文件；P0 已完成「数据目录跨底座接管」
  与「扩展/维度前置条件」两项实测。

### 2026-09-15

- 创建 AI 资料库与 MCP 接入实施计划。
- 确定系统保存原件、抽取文本和向量，Embedding 由系统调用。
- 确定生成式推理由外部 Agent 完成，MCP 不提供正式题库写权限。
- 确定题库无原文时仍可执行格式、结构和语言纠错，但禁止事实性答案修改及自动解析。
- 定义数据模型、MCP 工具、REST 管理接口、分阶段施工计划和 AC-AI-01～37。
